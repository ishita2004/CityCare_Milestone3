// All applications. Run by infra/deploy.py after the images and secrets exist.
param suffix string
param imageTag string
param computeLocation string = 'centralus'
param searchEndpoint string
param replicas int = 1
@description('Only these workloads are deployed; empty = all.')
param only array = []
param chatDeployment string = 'chat'

var tags = { project: 'smart-hospital', milestone: '3', data: 'synthetic' }
var acrServer = 'acrsmarthosp${suffix}.azurecr.io'
var kv = 'kv-smarthosp-${suffix}'
resource cae 'Microsoft.App/managedEnvironments@2024-03-01' existing = { name: 'cae-smarthosp-cus-${suffix}' }
resource law 'Microsoft.OperationalInsights/workspaces@2023-09-01' existing = { name: 'law-smarthosp-${suffix}' }
var aoai = 'aoai-smarthosp-${suffix}'

var services = [
  { name: 'identity', extra: { 'service-auth-key': 'SERVICE_AUTH_KEY', 'jwt-private-key': 'JWT_PRIVATE_KEY', 'seed-password': 'SEED_PASSWORD' }, max: 2 }
  { name: 'patient', extra: { 'field-encryption-key': 'FIELD_ENCRYPTION_KEY' }, max: 2 }
  { name: 'doctor', extra: {}, max: 2 }
  { name: 'appointment', extra: {}, max: 4 }
  { name: 'emr', extra: {}, max: 2 }
  { name: 'lab', extra: {}, max: 1 }
  { name: 'pharmacy', extra: {}, max: 1 }
  { name: 'billing', extra: {}, max: 1 }
  { name: 'bed', extra: {}, max: 1 }
  { name: 'notification', extra: { 'alert-webhook-key': 'ALERT_WEBHOOK_KEY' }, max: 1 }
]
var agents = ['concierge', 'triage', 'clinical-docs', 'lab-results', 'pharmacy-safety', 'billing-insurance', 'operations']

var common = [
  { name: 'ENVIRONMENT', value: 'demo' }
  { name: 'LOG_LEVEL', value: 'INFO' }
  { name: 'WARM_UP_KEYS', value: 'true' }
  { name: 'TRACE_SAMPLING_RATIO', value: '1.0' }
]
// inside the environment every app is reachable by name on port 80
var urls = [for s in services: { name: '${toUpper(s.name)}_URL', value: 'http://shp-${s.name}' }]
var agentUrls = [for a in agents: { name: 'A2A_${toUpper(replace(a, '-', '_'))}_URL', value: 'http://shp-${a}' }]
var inner = [{ name: 'ORCHESTRATOR_URL', value: 'http://shp-orchestrator' }, { name: 'GATEWAY_URL', value: 'http://shp-gateway' }]
var baseSecrets = { 'appinsights-connection': 'APPLICATIONINSIGHTS_CONNECTION_STRING', 'patient-ref-key': 'PATIENT_REF_HMAC_KEY' }
var busSecret = { 'servicebus-connection': 'SERVICEBUS_CONNECTION_STRING' }
var ai = [
  { name: 'AOAI_ENDPOINT', value: 'https://${aoai}.openai.azure.com/' }
  { name: 'FOUNDRY_ENDPOINT', value: 'https://${aoai}.services.ai.azure.com/api/projects/smarthosp' }
  { name: 'CHAT_DEPLOYMENT', value: chatDeployment }
  { name: 'SEARCH_ENDPOINT', value: searchEndpoint }
  { name: 'SEARCH_INDEX', value: 'smarthosp-kb' }
  { name: 'MAX_TOKENS_PER_REQUEST', value: '1500' }
  { name: 'DAILY_TOKEN_BUDGET', value: '400000' }
]

module svc 'app.bicep' = [for s in services: if (empty(only) || contains(only, s.name)) {
  name: 'app-${s.name}'
  params: {
    name: 'shp-${s.name}', workload: s.name, image: '${acrServer}/${s.name}:${imageTag}', suffix: suffix, environmentId: cae.id, envLocation: computeLocation
    acrServer: acrServer, keyVaultName: kv, migrate: true, minReplicas: s.name == 'appointment' ? replicas * 2 : replicas, maxReplicas: s.max, tags: tags
    // the booking path carries the load: more CPU and an earlier scale-out
    cpu: contains(['appointment', 'doctor'], s.name) ? '0.5' : '0.25', concurrency: s.name == 'appointment' ? 15 : 40
    kvRefs: union(baseSecrets, busSecret, { 'db-${s.name}': 'DATABASE_URL', 'client-${s.name}': 'SERVICE_CLIENT_SECRET' }, s.extra)
    env: concat(common, urls, inner, [{ name: 'SERVICE_NAME', value: '${s.name}-service' }, { name: 'SEED_DATA', value: 'true' }, { name: 'DB_POOL_SIZE', value: contains(['appointment', 'doctor'], s.name) ? '7' : '4' }, { name: 'DB_MAX_OVERFLOW', value: '0' }],
      s.name == 'billing' ? [{ name: 'BLOB_ENDPOINT', value: 'https://stsmarthosp${suffix}.blob.${environment().suffixes.storage}/' }] : [])
  }
}]

module orchestrator 'app.bicep' = if (empty(only) || contains(only, 'orchestrator')) {
  name: 'app-orchestrator'
  params: {
    name: 'shp-orchestrator', workload: 'orchestrator', image: '${acrServer}/orchestrator:${imageTag}', suffix: suffix, environmentId: cae.id, envLocation: computeLocation
    acrServer: acrServer, keyVaultName: kv, migrate: true, minReplicas: replicas, maxReplicas: 2, tags: tags
    kvRefs: union(baseSecrets, busSecret, { 'db-orchestrator': 'DATABASE_URL', 'client-orchestrator': 'SERVICE_CLIENT_SECRET' })
    env: concat(common, urls, inner, agentUrls, [{ name: 'SERVICE_NAME', value: 'agent-orchestrator' }, { name: 'APPROVAL_TIMEOUT_MIN', value: '60' }, { name: 'DB_POOL_SIZE', value: '3' }, { name: 'DB_MAX_OVERFLOW', value: '2' }])
  }
}

module agent 'app.bicep' = [for a in agents: if (empty(only) || contains(only, a)) {
  name: 'app-${a}'
  params: {
    name: 'shp-${a}', workload: a, image: '${acrServer}/${a}:${imageTag}', suffix: suffix, environmentId: cae.id, envLocation: computeLocation
    acrServer: acrServer, keyVaultName: kv, minReplicas: replicas, maxReplicas: 2, concurrency: 10, tags: tags
    kvRefs: baseSecrets
    env: concat(common, urls, inner, ai, [{ name: 'SERVICE_NAME', value: '${a}-agent' }])
  }
}]

module gateway 'app.bicep' = if (empty(only) || contains(only, 'gateway')) {
  name: 'app-gateway'
  params: {
    name: 'shp-gateway', workload: 'gateway', image: '${acrServer}/gateway:${imageTag}', suffix: suffix, environmentId: cae.id, envLocation: computeLocation
    acrServer: acrServer, keyVaultName: kv, external: true, minReplicas: replicas * 2, maxReplicas: 3, concurrency: 40, cpu: '0.5', tags: tags
    kvRefs: union(baseSecrets, busSecret, { 'client-gateway': 'SERVICE_CLIENT_SECRET' })
    env: concat(common, urls, inner, [{ name: 'SERVICE_NAME', value: 'gateway' }, { name: 'LOG_ANALYTICS_WORKSPACE_ID', value: law.properties.customerId }])
  }
}

output url string = 'https://shp-gateway.${cae.properties.defaultDomain}'
