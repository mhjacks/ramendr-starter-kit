import pytest
import validatedpatterns_tests.interop.application as application
import validatedpatterns_tests.interop.components as components
import validatedpatterns_tests.interop.subscription as subscription

# ── DR helpers ───────────────────────────────────────────────────────────────


def _get_condition(conditions, cond_type):
    for c in conditions or []:
        if c.get("type") == cond_type:
            return c
    return None


def _condition_status(conditions, cond_type):
    c = _get_condition(conditions, cond_type)
    if c is None:
        return None
    return c.get("status") == "True"


def _list_resource(client, api_version, kind):
    resource = client.resources.get(api_version=api_version, kind=kind)
    return resource.get().items


# ── Hub subscriptions ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "openshift_dyn_client",
    ["VP_HUBCONFIG"],
    indirect=True,
)
def test_subscription_status_hub(openshift_dyn_client):
    expected_subs = {
        "openshift-gitops-operator": ["openshift-gitops-operator"],
        "advanced-cluster-management": ["open-cluster-management"],
        "multicluster-engine": ["multicluster-engine"],
        # odf-multicluster-orchestrator installs into
        # openshift-operators (cluster-wide)
        "odf-multicluster-orchestrator": ["openshift-operators"],
        # cert-manager is managed by the RH operator
        # (openshift-cert-manager-operator)
        "openshift-cert-manager-operator": ["cert-manager-operator"],
    }
    subscription.assert_subscription_status(
        openshift_dyn_client,
        expected_subs,
    )


# ── Spoke subscriptions ──────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "openshift_dyn_client",
    ["VP_SPOKECONFIG", "VP_SPOKECONFIG_SECONDARY"],
    indirect=True,
)
def test_subscription_status_spoke(openshift_dyn_client):
    expected_subs = {
        "openshift-gitops-operator": ["openshift-gitops-operator"],
        "odf-operator": ["openshift-storage"],
        "kubevirt-hyperconverged": ["openshift-cnv"],
        # OADP subscription name is redhat-oadp-operator on spoke
        "redhat-oadp-operator": ["openshift-adp"],
        # Ramen DR cluster operator on spoke
        "ramen-dr-cluster-subscription": ["openshift-dr-system"],
    }
    subscription.assert_subscription_status(
        openshift_dyn_client,
        expected_subs,
    )


# ── Hub pod health ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "openshift_dyn_client",
    ["VP_HUBCONFIG"],
    indirect=True,
)
def test_pod_status_hub(openshift_dyn_client):
    # odf-multicluster-orchestrator and ramen DR hub pods
    # live in openshift-operators (cluster-wide);
    # we check that namespace for the whole operator ecosystem
    projects = [
        "patterns-operator",
        "open-cluster-management",
        "open-cluster-management-hub",
        "cert-manager",
        "cert-manager-operator",
        "cluster-ca-mgt",
        "vault",
        "vp-gitops",
        "external-secrets",
    ]
    components.assert_pod_status(openshift_dyn_client, projects, skip_check=[])


# ── Spoke pod health ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "openshift_dyn_client",
    ["VP_SPOKECONFIG", "VP_SPOKECONFIG_SECONDARY"],
    indirect=True,
)
def test_pod_status_spoke(openshift_dyn_client):
    # openshift-storage is intentionally excluded: ODF spawns
    # short-lived CronJob pods (storageclient-*-status-reporter-*)
    # that get garbage-collected between list and per-pod GET,
    # causing a spurious 404. ODF health on spokes is covered by
    # test_subscription_status_spoke and
    # test_drpc_available_and_peer_ready.
    projects = [
        "open-cluster-management-agent",
        "open-cluster-management-agent-addon",
        "openshift-cnv",
        "openshift-adp",
        "openshift-dr-system",
        "vp-gitops",
        "external-secrets",
    ]
    components.assert_pod_status(openshift_dyn_client, projects, skip_check=[])


# ── ACM ManagedCluster status ────────────────────────────────────────────────


@pytest.mark.parametrize(
    "openshift_dyn_client",
    ["VP_HUBCONFIG"],
    indirect=True,
)
def test_managed_clusters(openshift_dyn_client):
    # Both DR clusters must be imported and available in ACM
    components.assert_managed_clusters(
        openshift_dyn_client,
        ["ocp-primary", "ocp-secondary"],
    )


# ── ArgoCD reachability ──────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "openshift_dyn_client",
    ["VP_HUBCONFIG", "VP_SPOKECONFIG", "VP_SPOKECONFIG_SECONDARY"],
    indirect=True,
)
def test_argocd_reachable(openshift_dyn_client):
    components.assert_argocd_reachable(openshift_dyn_client)


# ── ArgoCD application health ────────────────────────────────────────────────


@pytest.mark.parametrize(
    "openshift_dyn_client",
    ["VP_HUBCONFIG"],
    indirect=True,
)
def test_argocd_applications_health_hub(openshift_dyn_client):
    # vp-gitops: ArgoCD application name.
    # vp-manage-proxy-cluster-ca OutOfSync: ESO schema defaults
    # (nullBytePolicy, deletionPolicy, engineVersion, mergePolicy)
    # not emitted by the chart; fixed via
    # ignoreDifferences in values-odf.yaml.
    projects = ["vp-gitops"]
    application.assert_argocd_applications(openshift_dyn_client, projects)


@pytest.mark.parametrize(
    "openshift_dyn_client",
    ["VP_SPOKECONFIG", "VP_SPOKECONFIG_SECONDARY"],
    indirect=True,
)
def test_argocd_applications_health_spoke(openshift_dyn_client):
    projects = ["vp-gitops"]
    application.assert_argocd_applications(openshift_dyn_client, projects)


# ── DR control-plane health ──────────────────────────────────────────────────


@pytest.mark.parametrize(
    "openshift_dyn_client",
    ["VP_HUBCONFIG"],
    indirect=True,
)
def test_drpolicy_validated(openshift_dyn_client):
    """All DRPolicy objects must have Validated=True."""
    policies = _list_resource(
        openshift_dyn_client,
        api_version="ramendr.openshift.io/v1alpha1",
        kind="DRPolicy",
    )
    assert policies, "No DRPolicy objects found on hub"

    failures = []
    for p in policies:
        name = p.metadata.name
        conditions = (p.status or {}).get("conditions", [])
        if not _condition_status(conditions, "Validated"):
            c = _get_condition(conditions, "Validated")
            reason = c.get("reason", "unknown") if c else "condition missing"
            message = c.get("message", "") if c else ""
            failures.append(f"{name}: Validated != True ({reason}: {message})")

    msg = "DRPolicy validation failures:\n" + "\n".join(failures)
    assert not failures, msg


@pytest.mark.parametrize(
    "openshift_dyn_client",
    ["VP_HUBCONFIG"],
    indirect=True,
)
def test_drcluster_available(openshift_dyn_client):
    """All DRClusters: phase=Available, Validated=True, not Fenced."""
    clusters = _list_resource(
        openshift_dyn_client,
        api_version="ramendr.openshift.io/v1alpha1",
        kind="DRCluster",
    )
    assert clusters, "No DRCluster objects found on hub"

    failures = []
    for c in clusters:
        name = c.metadata.name
        status = c.status or {}
        phase = status.get("phase", "")
        conditions = status.get("conditions", [])

        errors = []
        if phase != "Available":
            errors.append(f"phase={phase!r} (want 'Available')")
        if not _condition_status(conditions, "Validated"):
            cond = _get_condition(conditions, "Validated")
            if cond:
                reason = cond.get("reason", "condition missing")
            else:
                reason = "condition missing"
            errors.append(f"Validated != True ({reason})")
        # Fenced=True: cluster intentionally isolated for DR
        # testing; not expected in steady state
        if _condition_status(conditions, "Fenced") is True:
            errors.append("Fenced=True (cluster is fenced)")

        if errors:
            failures.append(f"{name}: " + "; ".join(errors))

    assert not failures, "DRCluster health failures:\n" + "\n".join(failures)


@pytest.mark.parametrize(
    "openshift_dyn_client",
    ["VP_HUBCONFIG"],
    indirect=True,
)
def test_drpc_available_and_peer_ready(openshift_dyn_client):
    """
    All DRPlacementControl objects must be Available=True and PeerReady=True.

    Protected may be False/Progressing during active replication and is not
    checked here — it reflects an in-flight state, not an error.
    """
    drpcs = _list_resource(
        openshift_dyn_client,
        api_version="ramendr.openshift.io/v1alpha1",
        kind="DRPlacementControl",
    )
    assert drpcs, "No DRPlacementControl objects found on hub"

    failures = []
    for d in drpcs:
        name = d.metadata.name
        namespace = d.metadata.namespace
        status = d.status or {}
        phase = status.get("phase", "")
        conditions = status.get("conditions", [])

        errors = []
        if phase not in (
            "Deployed",
            "Relocating",
            "FailingOver",
            "Relocated",
            "FailedOver",
        ):
            errors.append(f"phase={phase!r} (unexpected)")
        if not _condition_status(conditions, "Available"):
            cond = _get_condition(conditions, "Available")
            if cond:
                reason = cond.get("reason", "condition missing")
            else:
                reason = "condition missing"
            errors.append(f"Available != True ({reason})")
        if not _condition_status(conditions, "PeerReady"):
            cond = _get_condition(conditions, "PeerReady")
            if cond:
                reason = cond.get("reason", "condition missing")
            else:
                reason = "condition missing"
            errors.append(f"PeerReady != True ({reason})")

        if errors:
            failures.append(f"{namespace}/{name}: " + "; ".join(errors))

    assert not failures, "DRPC health failures:\n" + "\n".join(failures)


# ── RPO-compliance observability wiring (hub) ────────────────────────────────


@pytest.mark.parametrize(
    "openshift_dyn_client",
    ["VP_HUBCONFIG"],
    indirect=True,
)
def test_rpo_metrics_scrape_path(openshift_dyn_client):
    """
    The ramen hub operator must be scraped by hub platform Prometheus.

    The odr-hub-operator runs in openshift-operators (deployed there by the
    Data Foundation Multicluster Orchestrator) and its bundle ships
    ServiceMonitor ramen-hub-operator-metrics-monitor. Scrape happens only
    while openshift-operators carries openshift.io/cluster-monitoring=true
    (kept set by the observability chart's clusterMonitoringLabel job).
    Without it the RPO-compliance dashboard has no data.
    """
    namespaces = _list_resource(openshift_dyn_client, api_version="v1", kind="Namespace")
    ns = next((n for n in namespaces if n.metadata.name == "openshift-operators"), None)
    assert ns is not None, "openshift-operators namespace not found on hub"
    labels = ns.metadata.labels or {}
    assert labels.get("openshift.io/cluster-monitoring") == "true", (
        "openshift-operators is missing openshift.io/cluster-monitoring=true; "
        "ramen DRPC metrics will not be scraped"
    )

    monitors = _list_resource(
        openshift_dyn_client,
        api_version="monitoring.coreos.com/v1",
        kind="ServiceMonitor",
    )
    monitor = next(
        (
            m
            for m in monitors
            if m.metadata.name == "ramen-hub-operator-metrics-monitor"
            and m.metadata.namespace == "openshift-operators"
        ),
        None,
    )
    assert monitor is not None, (
        "ServiceMonitor ramen-hub-operator-metrics-monitor not found in "
        "openshift-operators; ramen DRPC metrics will not be scraped"
    )


@pytest.mark.parametrize(
    "openshift_dyn_client",
    ["VP_HUBCONFIG"],
    indirect=True,
)
def test_rpo_metrics_allowlist(openshift_dyn_client):
    """
    observability-metrics-custom-allowlist must collect the raw ramen DRPC
    gauges from the hub and record the per-DRPC RPO compliance series.
    """
    cms = _list_resource(openshift_dyn_client, api_version="v1", kind="ConfigMap")
    cm = next(
        (
            c
            for c in cms
            if c.metadata.name == "observability-metrics-custom-allowlist"
            and c.metadata.namespace == "open-cluster-management-observability"
        ),
        None,
    )
    assert cm is not None, (
        "observability-metrics-custom-allowlist ConfigMap not found in "
        "open-cluster-management-observability"
    )
    allowlist = dict(cm.data or {}).get("metrics_list.yaml", "")
    for metric in (
        "ramen_last_sync_timestamp_seconds",
        "ramen_policy_schedule_interval_seconds",
        "ramen_workload_protection_status",
    ):
        assert metric in allowlist, f"{metric} missing from metrics_list.yaml"
    assert "record: ramen_rpo_compliant" in allowlist, (
        "ramen_rpo_compliant recording rule missing from metrics_list.yaml"
    )
    # The metrics-collector feeds each record expr through a JSON rules file;
    # double quotes in label matchers break its parser, so matchers must be
    # single-quoted (see values-rdr-o11y.yaml).
    assert "{obj_type='DRPlacementControl'}" in allowlist, (
        "recording rule matchers must be single-quoted "
        "(e.g. obj_type='DRPlacementControl')"
    )
    assert '"DRPlacementControl"' not in allowlist, (
        "double-quoted matcher in recording rules breaks the metrics-collector"
    )


@pytest.mark.parametrize(
    "openshift_dyn_client",
    ["VP_HUBCONFIG"],
    indirect=True,
)
def test_rpo_compliance_dashboard(openshift_dyn_client):
    """
    The per-DRPC RPO-compliance Grafana dashboard must be published as a
    ConfigMap the multicluster-observability grafana-dashboard-loader picks up.
    """
    cms = _list_resource(openshift_dyn_client, api_version="v1", kind="ConfigMap")
    cm = next(
        (
            c
            for c in cms
            if c.metadata.name == "rdr-rpo-compliance"
            and c.metadata.namespace == "open-cluster-management-observability"
        ),
        None,
    )
    assert cm is not None, (
        "rdr-rpo-compliance dashboard ConfigMap not found in "
        "open-cluster-management-observability"
    )
    labels = cm.metadata.labels or {}
    assert labels.get("grafana-custom-dashboard") == "true", (
        "rdr-rpo-compliance needs grafana-custom-dashboard=true "
        "for the grafana-dashboard-loader"
    )
    dashboard = dict(cm.data or {}).get("rdr-rpo-compliance.json", "")
    assert '"uid": "rdr-rpo-compliance"' in dashboard, (
        "dashboard JSON missing or does not carry uid rdr-rpo-compliance"
    )
    assert "ramen_rpo_compliant" in dashboard, (
        "dashboard JSON does not query ramen_rpo_compliant"
    )


@pytest.mark.parametrize(
    "openshift_dyn_client",
    ["VP_HUBCONFIG"],
    indirect=True,
)
def test_rpo_console_link(openshift_dyn_client):
    """
    The console application launcher (the 3x3 grid in the console header)
    must carry a Disaster Recovery section link to the RPO-compliance
    Grafana dashboard, pointing at the observability Grafana route on the
    hub. Rendered by the openshift-observability chart consoleLinks key
    from overrides/values-rdr-rpo.yaml.
    """
    links = _list_resource(
        openshift_dyn_client,
        api_version="console.openshift.io/v1",
        kind="ConsoleLink",
    )
    link = next((l for l in links if l.metadata.name == "rdr-rpo-compliance"), None)
    assert link is not None, (
        "ConsoleLink rdr-rpo-compliance not found; the application launcher "
        "cannot reach the RPO dashboard"
    )
    assert link.spec.location == "ApplicationMenu", (
        "rdr-rpo-compliance must be an ApplicationMenu link"
    )
    menu = link.spec.applicationMenu
    assert menu is not None and menu.section == "Disaster Recovery", (
        "rdr-rpo-compliance must sit in the Disaster Recovery launcher section"
    )

    routes = _list_resource(
        openshift_dyn_client,
        api_version="route.openshift.io/v1",
        kind="Route",
    )
    grafana = next(
        (
            r
            for r in routes
            if r.metadata.name == "grafana"
            and r.metadata.namespace == "open-cluster-management-observability"
        ),
        None,
    )
    assert grafana is not None, (
        "grafana route not found in open-cluster-management-observability"
    )
    expected = (
        f"https://{grafana.spec.host}"
        "/d/rdr-rpo-compliance/regional-dr-rpo-compliance-per-drpc"
    )
    assert link.spec.href == expected, (
        f"rdr-rpo-compliance href {link.spec.href} does not match the "
        f"observability Grafana route ({expected})"
    )
