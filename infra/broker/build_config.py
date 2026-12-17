"""Generate the Service Bus emulator Config.json from events/topology.json (one source of truth)."""
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
topo = json.loads((ROOT / "events/topology.json").read_text())
base = {"DefaultMessageTimeToLive": topo["ttl"], "LockDuration": topo["lock_duration"],
        "MaxDeliveryCount": topo["max_delivery_count"], "DeadLetteringOnMessageExpiration": True,
        "ForwardDeadLetteredMessagesTo": "", "ForwardTo": "", "RequiresSession": False}
dedupe = {"RequiresDuplicateDetection": False, "DuplicateDetectionHistoryTimeWindow": "PT20S"}
consumers = sorted({s for subs in topo["topics"].values() for s in subs})
cfg = {"UserConfig": {"Namespaces": [{
    "Name": "sbemulatorns",
    # one inbox queue per consumer; every topic subscription auto-forwards into it
    "Queues": [{"Name": f"inbox-{c}", "Properties": {**base, **dedupe}} for c in consumers],
    "Topics": [{"Name": t, "Properties": {"DefaultMessageTimeToLive": topo["ttl"], **dedupe},
                "Subscriptions": [{"Name": s, "Properties": {**base, "ForwardTo": f"inbox-{s}"}, "Rules": []}
                                  for s in subs]} for t, subs in topo["topics"].items()]}],
    "Logging": {"Type": "File"}}}
(ROOT / "infra/broker/Config.json").write_text(json.dumps(cfg, indent=2) + "\n")
