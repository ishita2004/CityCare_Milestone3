// Alert rules, action group, workbooks, availability tests, database metrics, budget.
param suffix string
param location string = 'eastus2'
param gatewayUrl string
@secure()
param webhookKey string
@description('Optional e-mail receiver for the action group.')
param alertEmail string = ''
param enabled bool = true
param budgetAmount int = 25
param budgetStart string = '${utcNow('yyyy-MM')}-01'
var tags = { project: 'smart-hospital', milestone: '3', data: 'synthetic' }
var alerts = loadJsonContent('../../monitoring/alerts/alerts.json')
var boards = [
  { id: 'platform', title: 'Platform and Service Health', text: loadTextContent('../monitoring/platform.workbook.json') }
  { id: 'api', title: 'API and Dependency Performance', text: loadTextContent('../monitoring/api.workbook.json') }
  { id: 'clinical', title: 'Clinical Operations', text: loadTextContent('../monitoring/clinical.workbook.json') }
  { id: 'messaging', title: 'Messaging and Workflow', text: loadTextContent('../monitoring/messaging.workbook.json') }
  { id: 'agents', title: 'Agents and LLM', text: loadTextContent('../monitoring/agents.workbook.json') }
  { id: 'security', title: 'Security and Audit', text: loadTextContent('../monitoring/security.workbook.json') }
]
resource law 'Microsoft.OperationalInsights/workspaces@2023-09-01' existing = { name: 'law-smarthosp-${suffix}' }
resource appi 'Microsoft.Insights/components@2020-02-02' existing = { name: 'appi-smarthosp-${suffix}' }
resource pg 'Microsoft.DBforPostgreSQL/flexibleServers@2024-08-01' existing = { name: 'pg-smarthosp-cus-${suffix}' }

resource pgMetrics 'Microsoft.Insights/diagnosticSettings@2021-05-01-preview' = {
  scope: pg
  name: 'to-log-analytics'
  properties: { workspaceId: law.id, metrics: [{ category: 'AllMetrics', enabled: true }] }
}
resource group 'Microsoft.Insights/actionGroups@2023-01-01' = {
  name: 'ag-smarthosp-${suffix}'
  location: 'global'
  tags: tags
  properties: {
    groupShortName: 'smarthosp'
    enabled: true
    webhookReceivers: [{ name: 'operations-console', serviceUri: '${gatewayUrl}/v1/platform-alerts/webhook?key=${webhookKey}', useCommonAlertSchema: true }]
    emailReceivers: empty(alertEmail) ? [] : [{ name: 'on-call', emailAddress: alertEmail, useCommonAlertSchema: true }]
  }
}
resource rules 'Microsoft.Insights/scheduledQueryRules@2023-03-15-preview' = [for a in alerts: {
  name: 'alert-smarthosp-${a.name}-${suffix}'
  location: location
  tags: tags
  kind: 'LogAlert'
  properties: {
    displayName: 'Smart Hospital: ${a.name}'
    description: '${a.description}. Runbook: monitoring/runbook.md#${a.name}'
    severity: a.severity
    enabled: enabled
    scopes: [law.id]
    evaluationFrequency: a.frequencyMinutes == 60 ? 'PT1H' : 'PT${a.frequencyMinutes}M'
    windowSize: a.windowMinutes == 1440 ? 'P1D' : a.windowMinutes == 60 ? 'PT1H' : 'PT${a.windowMinutes}M'
    overrideQueryTimeRange: a.name == 'guardrail-spike' ? 'P2D' : a.name == 'service-down' ? 'PT2H' : null
    criteria: { allOf: [{ query: a.query, timeAggregation: 'Count', operator: 'GreaterThan', threshold: 0, failingPeriods: { numberOfEvaluationPeriods: 1, minFailingPeriodsToAlert: 1 } }] }
    autoMitigate: true
    skipQueryValidation: true // some tables appear only after the first event of their kind
    actions: { actionGroups: [group.id] }
  }
}]
resource books 'Microsoft.Insights/workbooks@2023-06-01' = [for b in boards: {
  name: guid(resourceGroup().id, suffix, b.id)
  location: location
  tags: tags
  kind: 'shared'
  properties: { displayName: 'Smart Hospital - ${b.title}', category: 'workbook', sourceId: law.id, serializedData: b.text, version: '1.0' }
}]
resource ping 'Microsoft.Insights/webtests@2022-06-15' = {
  name: 'ping-smarthosp-${suffix}'
  location: location
  tags: union(tags, { 'hidden-link:${appi.id}': 'Resource' })
  kind: 'standard'
  properties: {
    SyntheticMonitorId: 'ping-smarthosp-${suffix}'
    Name: 'Gateway ready'
    Enabled: enabled
    Frequency: 300
    Timeout: 30
    Kind: 'standard'
    RetryEnabled: true
    Locations: [{ Id: 'us-tx-sn1-azr' }, { Id: 'emea-nl-ams-azr' }]
    Request: { RequestUrl: '${gatewayUrl}/ready', HttpVerb: 'GET', ParseDependentRequests: false }
    ValidationRules: { ExpectedHttpStatusCode: 200, SSLCheck: true, SSLCertRemainingLifetimeCheck: 7 }
  }
}
resource budget 'Microsoft.Consumption/budgets@2023-11-01' = {
  name: 'budget-smarthosp-${suffix}'
  properties: {
    category: 'Cost'
    amount: budgetAmount
    timeGrain: 'Monthly'
    timePeriod: { startDate: budgetStart }
    filter: { tags: { name: 'project', operator: 'In', values: ['smart-hospital'] } }
    notifications: {
      at80: { enabled: true, operator: 'GreaterThan', threshold: 80, contactEmails: [], contactGroups: [group.id] }
      at100: { enabled: true, operator: 'GreaterThan', threshold: 100, contactEmails: [], contactGroups: [group.id] }
    }
  }
}

// The log rule 'database-pressure' needs metrics in the log store, which can be missing or late. These two watch the server itself.
resource pgAlerts 'Microsoft.Insights/metricAlerts@2018-03-01' = [for m in [
  { name: 'cpu', metric: 'cpu_percent', limit: 85 }
  { name: 'connections', metric: 'active_connections', limit: 120 }
]: {
  name: 'alert-smarthosp-database-pressure-${m.name}-${suffix}'
  location: 'global'
  tags: tags
  properties: {
    description: 'Database ${m.name} above the limit. Runbook: monitoring/runbook.md#database-pressure'
    severity: 3
    enabled: enabled
    scopes: [pg.id]
    evaluationFrequency: 'PT5M'
    windowSize: 'PT15M'
    criteria: {
      'odata.type': 'Microsoft.Azure.Monitor.SingleResourceMultipleMetricCriteria'
      allOf: [{ name: m.name, criterionType: 'StaticThresholdCriterion', metricName: m.metric, operator: 'GreaterThan', threshold: m.limit, timeAggregation: 'Average' }]
    }
    autoMitigate: true
    actions: [{ actionGroupId: group.id }]
  }
}]
