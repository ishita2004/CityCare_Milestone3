"""Single source of the monitoring pack. Writes dashboards.json, the Azure Workbooks, the query pack and the alert rules.

    python monitoring/build.py
"""
import json
import pathlib
import uuid

HERE = pathlib.Path(__file__).parent
ROOT = HERE.parent
SVC = "| where ('{Service}' == '*' or AppRoleName == '{Service}') "  # the brackets matter: conditions are added behind it with "and"
REQ = "AppRequests | where TimeGenerated {TimeRange} " + SVC
DEP = "AppDependencies | where TimeGenerated {TimeRange} " + SVC
TR = "AppTraces | where TimeGenerated {TimeRange} " + SVC
GW = "AppRequests | where TimeGenerated {TimeRange} and AppRoleName == 'gateway' "
BOOK = GW + "and Name == 'POST /v1/appointments' "


def met(name: str) -> str:
    return f"AppMetrics | where TimeGenerated {{TimeRange}} and Name == '{name}' "


def P(prop: str) -> str:
    return f"tostring(Properties['{prop}'])"


def panel(title, viz, kql, unit="", help="", wide=False, target=None):  # noqa: A002
    return {"title": title, "viz": viz, "unit": unit, "help": help, "wide": wide, "target": target, "kql": kql}


# target: {"op": ">=" or "<=", "value": n} colours the tile and prints the objective
def slo(title, kql, op, value, help, unit="%"):  # noqa: A002
    return panel(title, "tile", kql, unit, help, target={"op": op, "value": value})


DASHBOARDS = [
    {"id": "platform", "title": "Platform and Service Health", "audience": "SRE, on-call", "roles": ["sre"], "panels": [
        slo("Gateway availability", GW + "| summarize round(100.0 * countif(toint(ResultCode) < 500) / count(), 2)", ">=", 99.5, "SLO 99.5 percent of requests without a 5xx"),
        slo("Booking under 800 ms", BOOK + "| summarize round(100.0 * countif(DurationMs < 800) / count(), 1)", ">=", 95, "SLO 95 percent of bookings"),
        slo("Booking without 5xx", BOOK + "| summarize round(100.0 * countif(toint(ResultCode) < 500) / count(), 2)", ">=", 99, "SLO 99 percent of bookings"),
        panel("Services reporting", "tile", "AppRequests | union AppTraces, AppMetrics | where TimeGenerated > ago(10m) | summarize dcount(AppRoleName)", help="Roles that sent telemetry in the last 10 minutes"),
        panel("Requests by service", "line", REQ + "| summarize sum(ItemCount) by bin(TimeGenerated, {bin}), AppRoleName", wide=True),
        panel("Failure rate by service (5xx)", "line", REQ + "| summarize round(100.0 * countif(toint(ResultCode) >= 500) / count(), 2) by bin(TimeGenerated, {bin}), AppRoleName", "%"),
        panel("p95 latency by service", "line", REQ + "| summarize round(percentile(DurationMs, 95)) by bin(TimeGenerated, {bin}), AppRoleName", "ms"),
        panel("Running replicas", "bar", "AppMetrics | where TimeGenerated > ago(10m) | summarize Replicas = dcount(AppRoleInstance) by AppRoleName | order by Replicas desc", help="Distinct instances in the last 10 minutes"),
        panel("Container restarts and failures", "table", "ContainerAppSystemLogs_CL | where TimeGenerated {TimeRange} and Reason_s in ('ContainerTerminated', 'ContainerBackOff', 'ProbeFailed', 'ContainerCrashing', 'Error') | summarize Events = count(), Last = max(TimeGenerated) by App = ContainerAppName_s, Reason = Reason_s | order by Events desc | take 20"),
        panel("CPU per instance", "line", "AppPerformanceCounters | where TimeGenerated {TimeRange} " + SVC + "and Name == '% Processor Time' and Category == 'Process' | summarize round(avg(Value), 1) by bin(TimeGenerated, {bin}), AppRoleName", "%"),
        panel("Memory per instance", "line", "AppPerformanceCounters | where TimeGenerated {TimeRange} " + SVC + "and Name == 'Private Bytes' | summarize round(avg(Value) / 1048576) by bin(TimeGenerated, {bin}), AppRoleName", "MB"),
        panel("Service map", "table", "AppDependencies | where TimeGenerated {TimeRange} and (DependencyType startswith 'HTTP' or DependencyType == 'postgresql') | summarize Calls = sum(ItemCount), Failed = countif(Success == false), p95_ms = round(percentile(DurationMs, 95)) by From = AppRoleName, To = Target | order by Calls desc | take 40", wide=True, help="Who calls whom; the same data as the Application Map"),
        panel("Availability test", "line", "AppAvailabilityResults | where TimeGenerated {TimeRange} | summarize round(100.0 * countif(Success == true) / count(), 1) by bin(TimeGenerated, {bin}), Location", "%"),
        panel("Current revision", "table", "ContainerAppSystemLogs_CL | where TimeGenerated {TimeRange} and isnotempty(RevisionName_s) | summarize Last = max(TimeGenerated) by App = ContainerAppName_s, Revision = RevisionName_s | summarize arg_max(Last, Revision) by App | order by App asc"),
    ]},
    {"id": "api", "title": "API and Dependency Performance", "audience": "Developers, SRE", "roles": ["sre"], "panels": [
        panel("Requests", "tile", REQ + "| summarize sum(ItemCount)"),
        panel("p95 latency", "tile", REQ + "| summarize round(percentile(DurationMs, 95))", "ms"),
        panel("Slot cache hit rate", "tile", met("sh.cache.requests") + "| summarize round(100.0 * sumif(Sum, " + P("result") + " == 'hit') / sum(Sum), 1)", "%"),
        panel("Failed dependency calls", "tile", DEP + "and Success == false | summarize sum(ItemCount)"),
        panel("Slowest operations", "table", REQ + "| summarize Calls = sum(ItemCount), p50_ms = round(percentile(DurationMs, 50)), p95_ms = round(percentile(DurationMs, 95)), Max_ms = round(max(DurationMs)) by Service = AppRoleName, Operation = Name | order by p95_ms desc | take 15", wide=True),
        panel("Responses by status code", "line", REQ + "| where toint(ResultCode) >= 400 | summarize sum(ItemCount) by bin(TimeGenerated, {bin}), ResultCode"),
        panel("Errors by code", "bar", TR + "and isnotempty(" + P("error_code") + ") | summarize Errors = sum(ItemCount) by Code = " + P("error_code") + " | order by Errors desc | take 12"),
        panel("Database query p95", "line", DEP + "and DependencyType == 'postgresql' | summarize round(percentile(DurationMs, 95), 1) by bin(TimeGenerated, {bin}), AppRoleName", "ms"),
        panel("Database CPU and connections", "table", "AzureMetrics | where TimeGenerated {TimeRange} and ResourceProvider == 'MICROSOFT.DBFORPOSTGRESQL' and MetricName in ('cpu_percent', 'active_connections', 'memory_percent', 'storage_percent') | summarize Average = round(avg(Average), 1), Maximum = round(max(Maximum), 1) by MetricName"),
        panel("Dependency failures by target", "bar", DEP + "and Success == false | summarize Failed = sum(ItemCount) by Target | order by Failed desc | take 12"),
        panel("Circuit breaker events", "table", met("sh.http.circuit_events") + "| summarize Events = sum(Sum), Last = max(TimeGenerated) by Service = AppRoleName, Dependency = " + P("dependency") + ", State = " + P("state") + " | order by Last desc"),
    ]},
    {"id": "clinical", "title": "Clinical Operations", "audience": "Hospital operations", "roles": ["sre", "administrator"], "panels": [
        panel("Appointments booked", "tile", met("sh.appointments.booked") + "| summarize sum(Sum)"),
        panel("No-shows", "tile", met("sh.appointments.noshow") + "| summarize sum(Sum)"),
        slo("Critical alerts sent in 1 minute", met("sh.lab.critical_delivery_ms") + "| summarize round(100.0 * sumif(ItemCount, Max <= 60000) / sum(ItemCount), 1)", ">=", 99, "SLO 99 percent within one minute"),
        panel("Prescriptions issued", "tile", met("sh.prescriptions.issued") + "| summarize sum(Sum)"),
        panel("Bookings by channel", "line", met("sh.appointments.booked") + "| summarize sum(Sum) by bin(TimeGenerated, {bin}), Channel = " + P("channel")),
        panel("Bookings by department", "bar", met("sh.appointments.booked") + "| summarize Bookings = sum(Sum) by Department = " + P("department") + " | order by Bookings desc"),
        panel("Outpatient waiting time, average", "line", met("sh.opd.wait_ms") + "| summarize round(sum(Sum) / sum(ItemCount) / 60000, 1) by bin(TimeGenerated, {bin})", "min"),
        panel("Lab turnaround, average", "line", met("sh.lab.turnaround_ms") + "| summarize round(sum(Sum) / sum(ItemCount) / 60000, 1) by bin(TimeGenerated, {bin})", "min"),
        panel("Bed occupancy by ward", "bar", met("sh.beds.occupancy_ratio") + "| summarize arg_max(TimeGenerated, Sum, ItemCount) by Ward = " + P("ward") + " | project Ward, Occupancy = round(100.0 * Sum / ItemCount, 1) | order by Occupancy desc", "%"),
        panel("Critical alerts by state", "bar", met("sh.lab.critical_alerts") + "| summarize Alerts = sum(Sum) by State = " + P("status")),
        panel("Critical alert acknowledgement time, average", "line", met("sh.lab.critical_ack_ms") + "| summarize round(sum(Sum) / sum(ItemCount) / 60000, 2) by bin(TimeGenerated, {bin})", "min"),
        panel("Low stock events by category", "bar", met("sh.pharmacy.stock_low") + "| summarize Events = sum(Sum) by Category = " + P("category")),
    ]},
    {"id": "messaging", "title": "Messaging and Workflow", "audience": "SRE, developers", "roles": ["sre"], "panels": [
        slo("Events without dead-letter", "AppMetrics | where TimeGenerated {TimeRange} and Name in ('sh.events.consumed', 'sh.events.dead_lettered') | summarize c = sumif(Sum, Name == 'sh.events.consumed'), d = sumif(Sum, Name == 'sh.events.dead_lettered') | project round(100.0 * c / (c + d), 2)", ">=", 99.9, "SLO 99.9 percent of events"),
        slo("Lab result to record in 60 s", "AppTraces | where TimeGenerated {TimeRange} and Message in ('event.consumed') and AppRoleName == 'emr-service' and " + P("event_type") + " == 'LabResultReady' | project OperationId, Done = TimeGenerated | join kind=inner (AppDependencies | where TimeGenerated {TimeRange} and Name == 'event.publish' and " + P("event_type") + " == 'LabResultReady' | project OperationId, Sent = TimeGenerated) on OperationId | summarize round(100.0 * countif(Done - Sent < 60s) / count(), 1)", ">=", 95, "SLO 95 percent within 60 seconds"),
        panel("Messages in dead-letter queues", "tile", met("sh.events.dlq_messages") + "| summarize arg_max(TimeGenerated, Max) by " + P("subscription") + " | summarize sum(Max)", target={"op": "<=", "value": 0}, help="Should be zero"),
        panel("Outbox backlog", "tile", met("sh.events.outbox_backlog") + "| summarize arg_max(TimeGenerated, Max) by AppRoleName | summarize sum(Max)"),
        panel("Active messages by consumer", "line", met("sh.events.active_messages") + "| summarize max(Max) by bin(TimeGenerated, {bin}), Consumer = " + P("subscription")),
        panel("Dead-letter messages by consumer", "line", met("sh.events.dlq_messages") + "| summarize max(Max) by bin(TimeGenerated, {bin}), Consumer = " + P("subscription")),
        panel("Oldest waiting message", "line", met("sh.events.oldest_age_ms") + "| summarize round(max(Max) / 1000, 1) by bin(TimeGenerated, {bin}), Consumer = " + P("subscription"), "s"),
        panel("Published and consumed events", "line", "AppMetrics | where TimeGenerated {TimeRange} and Name in ('sh.events.published', 'sh.events.consumed') | summarize sum(Sum) by bin(TimeGenerated, {bin}), Kind = iff(Name endswith 'published', 'published', 'consumed')", help="Consumed is higher because one event has several consumers"),
        panel("Event latency by type", "table", met("sh.events.latency_ms") + "| summarize Events = sum(ItemCount), Average_ms = round(sum(Sum) / sum(ItemCount)), Max_ms = round(max(Max)) by Event = " + P("event_type") + " | order by Average_ms desc", wide=True),
        panel("Admission workflow progress", "bar", met("sh.events.consumed") + "| extend e = " + P("event_type") + " | where e in ('PatientAdmitted', 'PatientTransferred', 'PatientDischarged', 'EncounterClosed', 'InvoiceGenerated', 'AdmissionCancelled') | summarize Steps = sum(Sum) by Step = e", help="Steps handled by all consumers"),
        panel("Notifications by status", "bar", met("sh.notifications.sent") + "| summarize Messages = sum(Sum) by Status = " + P("status")),
    ]},
    {"id": "agents", "title": "Agents and LLM", "audience": "AI engineers, administrators", "roles": ["sre", "administrator"], "panels": [
        slo("Agent runs without system error", met("sh.agent.runs") + "| summarize round(100.0 * sumif(Sum, " + P("status") + " != 'failed') / sum(Sum), 1)", ">=", 97, "SLO 97 percent"),
        panel("Tokens used", "tile", met("sh.llm.tokens") + "| summarize sum(Sum)"),
        panel("Estimated model cost", "tile", met("sh.llm.tokens") + "| summarize round(sumif(Sum, " + P("kind") + " == 'input') * 0.05 / 1000000 + sumif(Sum, " + P("kind") + " == 'output') * 0.40 / 1000000, 4)", "USD", "List price of gpt-5-nano: 0.05 USD input and 0.40 USD output per million tokens"),
        panel("Empty retrieval rate", "tile", met("sh.rag.requests") + "| summarize round(100.0 * sumif(Sum, " + P("result") + " == 'empty') / sum(Sum), 1)", "%"),
        panel("Runs by agent", "line", met("sh.agent.runs") + "| summarize sum(Sum) by bin(TimeGenerated, {bin}), Agent = " + P("agent")),
        panel("Runs by agent and status", "table", met("sh.agent.runs") + "| summarize Runs = sum(Sum) by Agent = " + P("agent") + ", Status = " + P("status") + " | order by Runs desc"),
        panel("Agent response time", "table", "AppDependencies | where TimeGenerated {TimeRange} and Name == 'agent.run' | summarize Runs = count(), p50_ms = round(percentile(DurationMs, 50)), p95_ms = round(percentile(DurationMs, 95)) by Agent = " + P("agent") + " | order by p95_ms desc"),
        panel("Guardrail blocks by rule", "bar", met("sh.agent.guardrail_blocks") + "| summarize Blocks = sum(Sum) by Rule = " + P("rule") + " | order by Blocks desc"),
        panel("Approvals", "bar", met("sh.agent.approvals") + "| summarize Approvals = sum(Sum) by Status = " + P("status")),
        panel("Approval waiting time, average", "line", met("sh.agent.approval_wait_ms") + "| summarize round(sum(Sum) / sum(ItemCount) / 60000, 1) by bin(TimeGenerated, {bin}), Agent = " + P("agent"), "min"),
        panel("Tokens and cost per agent and day", "table", met("sh.llm.tokens") + "| summarize Input = sumif(Sum, " + P("kind") + " == 'input'), Output = sumif(Sum, " + P("kind") + " == 'output') by Day = format_datetime(TimeGenerated, 'yyyy-MM-dd'), Agent = " + P("agent") + " | extend Cost_USD = round(Input * 0.05 / 1000000 + Output * 0.40 / 1000000, 5) | order by Day desc, Input desc", wide=True),
        panel("Model latency p95", "line", "AppDependencies | where TimeGenerated {TimeRange} and Name == 'llm.call' | summarize round(percentile(DurationMs, 95)) by bin(TimeGenerated, {bin})", "ms"),
        panel("Model errors by code", "bar", met("sh.llm.errors") + "| summarize Errors = sum(Sum) by Code = " + P("code"), help="429 means the model deployment is throttling"),
        panel("Retrieval latency, average", "line", met("sh.rag.latency_ms") + "| summarize round(sum(Sum) / sum(ItemCount)) by bin(TimeGenerated, {bin}), Source = " + P("backend"), "ms"),
    ]},
    {"id": "security", "title": "Security and Audit", "audience": "Security officer, administrators", "roles": ["sre", "administrator"], "panels": [
        panel("Failed sign-ins", "tile", "AppTraces | where TimeGenerated {TimeRange} and Message == 'auth.login_failed' | summarize sum(ItemCount)"),
        panel("Rejected tokens", "tile", "AppTraces | where TimeGenerated {TimeRange} and Message == 'auth.failed' | summarize sum(ItemCount)"),
        panel("Forbidden requests", "tile", "AppTraces | where TimeGenerated {TimeRange} and Message == 'access.denied' | summarize sum(ItemCount)"),
        panel("Audit records", "tile", "AppTraces | where TimeGenerated {TimeRange} and Message == 'audit.access' | summarize sum(ItemCount)"),
        panel("Authentication failures over time", "line", met("sh.auth.failures") + "| summarize sum(Sum) by bin(TimeGenerated, {bin}), Reason = " + P("reason"), wide=True),
        panel("Forbidden requests by role and service", "table", "AppTraces | where TimeGenerated {TimeRange} and Message == 'access.denied' | summarize Denied = sum(ItemCount), Last = max(TimeGenerated) by Role = " + P("user_role") + ", Service = AppRoleName, Operation = " + P("operation") + " | order by Denied desc | take 20"),
        panel("Access to patient records by role", "bar", "AppTraces | where TimeGenerated {TimeRange} and Message == 'audit.access' | summarize Reads = sum(ItemCount) by Role = " + P("user_role") + " | order by Reads desc"),
        panel("Record access outside working hours", "table", "AppTraces | where TimeGenerated {TimeRange} and Message == 'audit.access' and tolower(" + P("after_hours") + ") == 'true' | summarize Access = sum(ItemCount), Last = max(TimeGenerated) by Role = " + P("user_role") + ", Resource = " + P("resource") + " | order by Access desc"),
        panel("Accounts with the most record access", "table", "AppTraces | where TimeGenerated {TimeRange} and Message == 'audit.access' | summarize Records = sum(ItemCount), Patients = dcount(" + P("patient_ref") + ") by Account = " + P("subject") + " | order by Records desc | take 10", help="Patients are counted by pseudonym"),
        panel("Audit volume", "line", "AppTraces | where TimeGenerated {TimeRange} and Message == 'audit.access' | summarize sum(ItemCount) by bin(TimeGenerated, {bin}), AppRoleName"),
        panel("Guardrail decisions", "bar", "AppTraces | where TimeGenerated {TimeRange} and Message startswith 'guardrail.' | summarize Decisions = sum(ItemCount) by Rule = " + P("rule")),
    ]},
]

# name, severity, window, frequency, threshold (rows > 0 unless given), description, query
M = "AppMetrics | where Name == "
ALERTS = [
    ("service-down", 1, 5, 1, "A service stopped sending telemetry or its availability test fails",
     "AppMetrics | summarize Last = max(TimeGenerated) by AppRoleName | where Last < ago(150s)"),
    ("failure-rate", 2, 5, 5, "More than 5 percent of requests of a service fail with 5xx",
     "AppRequests | summarize Total = count(), Failed = countif(toint(ResultCode) >= 500) by AppRoleName | where Total >= 20 and 100.0 * Failed / Total > 5"),
    ("booking-slow", 3, 10, 5, "Booking p95 above 800 ms for 10 minutes",
     "AppRequests | where AppRoleName == 'gateway' and Name == 'POST /v1/appointments' | summarize p95 = percentile(DurationMs, 95), n = count() | where n >= 5 and p95 > 800"),
    ("dead-letter", 2, 10, 5, "A dead-letter queue is not empty or events were dead-lettered",
     "AppMetrics | where (Name == 'sh.events.dlq_messages' and Max > 0) or Name == 'sh.events.dead_lettered' | summarize Waiting = maxif(Max, Name == 'sh.events.dlq_messages'), New = sumif(Sum, Name == 'sh.events.dead_lettered'), Age = now() - minif(TimeGenerated, Max > 0) by Consumer = coalesce(" + P("subscription") + ", " + P("service") + ") | where New > 0 or Waiting > 5 or (Waiting > 0 and Age > 8m)"),
    ("event-backlog", 2, 5, 1, "The oldest waiting event is older than 2 minutes",
     M + "'sh.events.oldest_age_ms' | summarize Age = max(Max) by Consumer = " + P("subscription") + " | where Age > 120000"),
    ("critical-lab-late", 1, 5, 5, "A critical lab alert was not sent in 1 minute or not acknowledged in time",
     "AppTraces | where Message == 'lab.critical_ack_late' | project AppRoleName | union (" + M + "'sh.lab.critical_delivery_ms' and Max > 60000 | project AppRoleName)"),
    ("container-restarts", 2, 15, 5, "A container restarted more than 3 times in 15 minutes",
     "ContainerAppSystemLogs_CL | where Reason_s in ('ContainerTerminated', 'ContainerBackOff', 'ContainerCrashing') | summarize n = count() by ContainerAppName_s | where n > 3"),
    ("database-pressure", 3, 10, 5, "Database CPU above 85 percent or connections above 80 percent for 10 minutes",
     "AzureMetrics | where ResourceProvider == 'MICROSOFT.DBFORPOSTGRESQL' and MetricName in ('cpu_percent', 'active_connections') | summarize v = avg(Average) by MetricName | where (MetricName == 'cpu_percent' and v > 85) or (MetricName == 'active_connections' and v > 120)"),
    ("llm-throttled", 3, 10, 5, "More than 10 percent of model calls are throttled or fail",
     "let e = toscalar(" + M + "'sh.llm.errors' and TimeGenerated > ago(10m) | summarize sum(Sum)); let ok = toscalar(" + M + "'sh.llm.latency_ms' and TimeGenerated > ago(10m) | summarize sum(ItemCount)); print Errors = coalesce(e, 0.0), Calls = coalesce(todouble(ok), 0.0) | where Errors >= 3 and Errors / (Errors + Calls) > 0.10"),
    ("guardrail-spike", 3, 60, 15, "Guardrail blocks are more than 3 times the usual hourly number",
     "let now_ = toscalar(" + M + "'sh.agent.guardrail_blocks' and TimeGenerated > ago(1h) | summarize sum(Sum)); let base = toscalar(" + M + "'sh.agent.guardrail_blocks' and TimeGenerated between (ago(25h) .. ago(1h)) | summarize sum(Sum) / 24.0); print Now = coalesce(now_, 0.0), Base = coalesce(base, 0.0) | where Now >= 10 and Now > 3 * Base"),
    ("suspicious-access", 2, 5, 5, "More than 10 rejected or forbidden requests from one source in 5 minutes, or restricted records opened after hours",
     "AppTraces | where Message in ('access.denied', 'auth.failed', 'auth.login_failed') | summarize n = sum(ItemCount) by Who = coalesce(" + P("source") + ", " + P("subject") + ") | where n > 10 | project Who, n | union (AppTraces | where Message == 'audit.access' and tolower(" + P("after_hours") + ") == 'true' and " + P("user_role") + " !in ('doctor', 'nurse', 'system', 'patient') | summarize n = sum(ItemCount) by Who = " + P("subject") + " | where n > 10)"),
    ("token-budget", 3, 1440, 60, "Model use reached 80 percent of the daily budget",
     M + "'sh.llm.tokens' | summarize Tokens = sum(Sum) by Agent = " + P("agent") + " | where Tokens > 0.8 * 400000"),
]

QUERIES = {
    # the six reference queries of the brief
    "01-trace-one-request": ("Everything that belongs to one correlation id, across services", "let cid = 'c-REPLACE';\nunion AppRequests, AppDependencies, AppTraces, AppExceptions\n| where tostring(Properties['correlation_id']) == cid\n| project TimeGenerated, Type, AppRoleName, Name = coalesce(Name, Message), DurationMs, ResultCode, OperationId\n| order by TimeGenerated asc"),
    "02-failure-rate-by-service": ("Failure rate per service", "AppRequests\n| where TimeGenerated > ago(1h)\n| summarize Total = sum(ItemCount), Failed = sumif(ItemCount, toint(ResultCode) >= 500) by AppRoleName\n| extend FailurePct = round(100.0 * Failed / Total, 2)\n| order by FailurePct desc"),
    "03-slowest-operations": ("p95 per operation", "AppRequests\n| where TimeGenerated > ago(1h)\n| summarize Calls = sum(ItemCount), p50 = percentile(DurationMs, 50), p95 = percentile(DurationMs, 95) by AppRoleName, Name\n| order by p95 desc\n| take 20"),
    "04-errors-by-code": ("Errors by code of the error catalogue", "AppTraces\n| where TimeGenerated > ago(24h) and isnotempty(tostring(Properties['error_code']))\n| summarize Count = sum(ItemCount), Last = max(TimeGenerated) by AppRoleName, Code = tostring(Properties['error_code'])\n| order by Count desc"),
    "05-agent-performance": ("Runs, errors and latency per agent", "AppDependencies\n| where TimeGenerated > ago(24h) and Name == 'agent.run'\n| summarize Runs = count(), Failed = countif(tostring(Properties['status']) == 'failed'), p50 = percentile(DurationMs, 50), p95 = percentile(DurationMs, 95) by Agent = tostring(Properties['agent'])"),
    "06-tokens-per-agent": ("Token use and cost per agent and day", "AppMetrics\n| where TimeGenerated > ago(7d) and Name == 'sh.llm.tokens'\n| summarize In = sumif(Sum, tostring(Properties['kind']) == 'input'), Out = sumif(Sum, tostring(Properties['kind']) == 'output') by bin(TimeGenerated, 1d), Agent = tostring(Properties['agent'])\n| extend CostUSD = round(In * 0.05 / 1e6 + Out * 0.40 / 1e6, 5)"),
    # own queries
    "07-slow-trace-breakdown": ("Where the time of the slowest booking went", "let op = toscalar(AppRequests | where TimeGenerated > ago(1h) and AppRoleName == 'gateway' and Name == 'POST /v1/appointments' | top 1 by DurationMs | project OperationId);\nunion AppRequests, AppDependencies\n| where TimeGenerated > ago(1h) and OperationId == op\n| project TimeGenerated, AppRoleName, Name, DurationMs, ParentId, Id\n| order by TimeGenerated asc"),
    "08-dead-letter-causes": ("Why events were dead-lettered", "AppTraces\n| where TimeGenerated > ago(24h) and Message == 'event.dead_lettered'\n| summarize Events = sum(ItemCount), Last = max(TimeGenerated) by Consumer = AppRoleName, Event = tostring(Properties['event_type']), Reason = tostring(Properties['reason'])"),
    "09-critical-alert-timeline": ("Each critical lab value from detection to acknowledgement", "AppTraces\n| where TimeGenerated > ago(24h) and Message in ('lab.critical_detected', 'lab.critical_acknowledged', 'lab.critical_ack_late', 'notification.delivery', 'agent.run')\n| project TimeGenerated, AppRoleName, Message, Cid = tostring(Properties['correlation_id']), OperationId\n| order by Cid asc, TimeGenerated asc"),
    "10-suspicious-access": ("Accounts with many refusals, by address", "AppTraces\n| where TimeGenerated > ago(24h) and Message in ('access.denied', 'auth.failed', 'auth.login_failed')\n| summarize Refusals = sum(ItemCount), First = min(TimeGenerated), Last = max(TimeGenerated) by Source = tostring(Properties['source']), Account = tostring(Properties['subject']), Message\n| where Refusals > 5\n| order by Refusals desc"),
    "11-guardrail-trend": ("Guardrail blocks per hour and rule", "AppMetrics\n| where TimeGenerated > ago(24h) and Name == 'sh.agent.guardrail_blocks'\n| summarize Blocks = sum(Sum) by bin(TimeGenerated, 1h), Rule = tostring(Properties['rule'])\n| render timechart"),
    "12-privacy-check": ("Must return no rows: names or contact details in any telemetry (T9). Put synthetic names in the list", "let names = dynamic(['REPLACE-1', 'REPLACE-2']);\nunion AppTraces, AppRequests, AppDependencies, AppExceptions\n| where TimeGenerated > ago(7d)\n| where tostring(pack_all()) has_any (names)\n| project TimeGenerated, Type, AppRoleName"),
    "13-booking-slo-burn": ("Error budget used by bookings per hour", "AppRequests\n| where TimeGenerated > ago(24h) and AppRoleName == 'gateway' and Name == 'POST /v1/appointments'\n| summarize Total = count(), Slow = countif(DurationMs >= 800), Failed = countif(toint(ResultCode) >= 500) by bin(TimeGenerated, 1h)\n| extend LatencyBudgetUsed = round(Slow / (0.05 * Total), 2), ErrorBudgetUsed = round(Failed / (0.01 * Total), 2)"),
}


def workbook(d: dict) -> dict:
    """Azure Workbook (gallery template). The time range and service parameters drive every query."""
    items: list[dict] = [
        {"type": 1, "content": {"json": f"# {d['title']}\nAudience: {d['audience']}. Synthetic data only."}, "name": "title"},
        {"type": 9, "name": "parameters", "content": {"version": "KqlParameterItem/1.0", "queryType": 0, "resourceType": "microsoft.operationalinsights/workspaces", "parameters": [
            {"id": str(uuid.uuid5(uuid.NAMESPACE_URL, d["id"] + "t")), "version": "KqlParameterItem/1.0", "name": "TimeRange", "type": 4, "isRequired": True, "value": {"durationMs": 86400000},
             "typeSettings": {"selectableValues": [{"durationMs": x} for x in (3600000, 14400000, 86400000, 172800000, 604800000)]}},
            {"id": str(uuid.uuid5(uuid.NAMESPACE_URL, d["id"] + "s")), "version": "KqlParameterItem/1.0", "name": "Service", "type": 2, "isRequired": True, "value": "*",
             "query": "AppRequests | where TimeGenerated > ago(7d) | distinct AppRoleName | project value = AppRoleName, label = AppRoleName | union (print value = '*', label = 'All services') | order by value asc",
             "queryType": 0, "resourceType": "microsoft.operationalinsights/workspaces"}]}}]
    for n, p in enumerate(d["panels"]):
        c = {"version": "KqlItem/1.0", "query": p["kql"].replace("{bin}", "{TimeRange:grain}"), "size": 4 if p["viz"] == "tile" else 1,
             "title": p["title"] + (f" ({p['unit']})" if p["unit"] else ""), "queryType": 0, "resourceType": "microsoft.operationalinsights/workspaces",
             "visualization": {"tile": "table", "line": "linechart", "bar": "barchart", "table": "table"}[p["viz"]]}
        items.append({"type": 3, "content": c, "customWidth": "25" if p["viz"] == "tile" else "100" if p["wide"] else "50", "name": f"panel-{n}"})
    return {"version": "Notebook/1.0", "items": items, "$schema": "https://github.com/Microsoft/Application-Insights-Workbooks/blob/master/schema/workbook.json"}


def write(path: pathlib.Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(obj if isinstance(obj, str) else json.dumps(obj, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")


def main() -> None:
    write(HERE / "dashboards.json", {"dashboards": DASHBOARDS})
    for d in DASHBOARDS:
        write(ROOT / f"infra/monitoring/{d['id']}.workbook.json", workbook(d))
    for name, (about, kql) in QUERIES.items():
        write(HERE / f"queries/{name}.kql", f"// {about}\n{kql}\n")
    write(HERE / "alerts/alerts.json", [{"name": n, "severity": s, "windowMinutes": w, "frequencyMinutes": f, "description": t, "query": q}
                                        for n, s, w, f, t, q in ALERTS])
    print(f"{len(DASHBOARDS)} dashboards, {sum(len(d['panels']) for d in DASHBOARDS)} panels, {len(QUERIES)} queries, {len(ALERTS)} alerts")


if __name__ == "__main__":
    main()
