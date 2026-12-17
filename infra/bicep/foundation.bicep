// Smart Hospital Platform - Phase 2 Azure foundation (cheapest workable SKUs).
// Deploy: az deployment group create -g <rg> -f infra/bicep/foundation.bicep -p suffix=<suf> pgPassword=<from Key Vault>
targetScope = 'resourceGroup'

@description('Random suffix that keeps global names unique and isolates one deployment from another.')
param suffix string
param location string = 'eastus2'
@description('Region for the database and the containers (kept together for latency). Separate because PostgreSQL capacity varies by region.')
param computeLocation string = 'centralus'
@secure()
param pgPassword string
@description('Object id of the human/CI deployer (Key Vault + data-plane access for scripts).')
param deployerObjectId string
@allowed(['User', 'ServicePrincipal'])
param deployerType string = 'User'
param pgSku string = 'Standard_B1ms'
param searchSku string = 'free'
@description('Reuse an existing AI Search service in this resource group (no extra cost). Empty = create one. Index-scoped roles for a reused service are granted by infra/deploy.py.')
param existingSearchName string = ''
@description('Set to false on reruns: the model deployments already exist and must not be requested again.')
param deployModels bool = true
param chatModel string = 'gpt-5-nano'
param chatVersion string = '2025-08-07'
param chatCapacity int = 100
param embedCapacity int = 50
@allowed(['Standard', 'GlobalStandard'])
param embedSku string = 'Standard'

param services array = [
  'gateway', 'identity', 'patient', 'doctor', 'appointment', 'emr', 'lab', 'pharmacy', 'billing', 'bed', 'notification'
]
param agents array = [
  'orchestrator', 'concierge', 'triage', 'clinical-docs', 'lab-results', 'pharmacy-safety', 'billing-insurance', 'operations'
]

var tags = { project: 'smart-hospital', milestone: '3', data: 'synthetic' }
var workloads = concat(services, agents)

resource law 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: 'law-smarthosp-${suffix}'
  location: location
  tags: tags
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: 30
    workspaceCapping: { dailyQuotaGb: json('10') } // cost guard
  }
}

resource appi 'Microsoft.Insights/components@2020-02-02' = {
  name: 'appi-smarthosp-${suffix}'
  location: location
  kind: 'web'
  tags: tags
  properties: { Application_Type: 'web', WorkspaceResourceId: law.id, IngestionMode: 'LogAnalytics' }
}

resource acr 'Microsoft.ContainerRegistry/registries@2023-07-01' = {
  name: 'acrsmarthosp${suffix}'
  location: location
  tags: tags
  sku: { name: 'Basic' }
  properties: { adminUserEnabled: false }
}

resource kv 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: 'kv-smarthosp-${suffix}'
  location: location
  tags: tags
  properties: {
    tenantId: subscription().tenantId
    sku: { family: 'A', name: 'standard' }
    enableRbacAuthorization: true
    enableSoftDelete: true
    softDeleteRetentionInDays: 7
  }
}

resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: 'stsmarthosp${suffix}'
  location: location
  tags: tags
  sku: { name: 'Standard_LRS' }
  kind: 'StorageV2'
  properties: { minimumTlsVersion: 'TLS1_2', allowBlobPublicAccess: false, supportsHttpsTrafficOnly: true }
  resource blob 'blobServices' = {
    name: 'default'
    resource invoices 'containers' = { name: 'invoices' }
  }
}

resource pg 'Microsoft.DBforPostgreSQL/flexibleServers@2024-08-01' = {
  name: 'pg-smarthosp-cus-${suffix}'
  location: computeLocation
  tags: tags
  sku: { name: pgSku, tier: 'Burstable' }
  properties: {
    version: '16'
    administratorLogin: 'pgadmin'
    administratorLoginPassword: pgPassword
    storage: { storageSizeGB: 32, autoGrow: 'Disabled' }
    backup: { backupRetentionDays: 7, geoRedundantBackup: 'Disabled' }
    highAvailability: { mode: 'Disabled' }
  }
  // 0.0.0.0 = "allow Azure services"; private endpoint is the documented stretch goal.
  resource fw 'firewallRules' = { name: 'AllowAzureServices', properties: { startIpAddress: '0.0.0.0', endIpAddress: '0.0.0.0' } }
}

resource aoai 'Microsoft.CognitiveServices/accounts@2025-06-01' = {
  name: 'aoai-smarthosp-${suffix}'
  location: location
  tags: tags
  kind: 'AIServices'
  identity: { type: 'SystemAssigned' }
  sku: { name: 'S0' }
  properties: { customSubDomainName: 'aoai-smarthosp-${suffix}', allowProjectManagement: true, publicNetworkAccess: 'Enabled' }

  resource project 'projects' = {
    name: 'smarthosp'
    location: location
    identity: { type: 'SystemAssigned' }
    properties: {}
    dependsOn: [embed]
  }
  resource chat 'deployments' = if (deployModels) {
    name: 'chat'
    sku: { name: 'GlobalStandard', capacity: chatCapacity }
    properties: { model: { format: 'OpenAI', name: chatModel, version: chatVersion } }
  }
  resource embed 'deployments' = if (deployModels) {
    name: 'embed'
    sku: { name: embedSku, capacity: embedCapacity }
    properties: { model: { format: 'OpenAI', name: 'text-embedding-3-small', version: '1' } }
    dependsOn: [chat]
  }
}

resource search 'Microsoft.Search/searchServices@2023-11-01' = if (empty(existingSearchName)) {
  name: 'srch-smarthosp-${suffix}'
  location: location
  tags: tags
  sku: { name: searchSku }
  properties: { replicaCount: 1, partitionCount: 1, authOptions: { aadOrApiKey: { aadAuthFailureMode: 'http403' } } }
}

resource cae 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: 'cae-smarthosp-cus-${suffix}'
  location: computeLocation
  tags: tags
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: { customerId: law.properties.customerId, sharedKey: law.listKeys().primarySharedKey }
    }
    workloadProfiles: [{ name: 'Consumption', workloadProfileType: 'Consumption' }]
  }
}

// ---------- one managed identity per workload, least privilege ----------
resource ids 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = [for w in workloads: {
  name: 'id-smarthosp-${w}-${suffix}'
  location: location
  tags: tags
}]
resource idBroker 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'id-smarthosp-broker-${suffix}'
  location: location
  tags: tags
}

var role = {
  acrPull: '7f951dda-4ed3-4680-a7ca-43fe172d538d'
  kvOfficer: 'b86a8fe4-44ce-4948-aee5-eccb2c155cd7'
  openaiUser: '5e0bd9bd-7b93-4f28-af87-19fc36ad61bd'
  searchReader: '1407120a-92aa-4202-b7e9-c0e197c71c8f'
  searchContributor: '8ebe5a00-799e-43f5-93ac-243d3dce84a7'
  searchService: '7ca78c08-252a-4471-8644-bb5ff32d4ba0'
  blobContributor: 'ba92f5b4-2d11-453d-a403-e96b0029c9fe'
  lawReader: '73c42c96-874c-492b-b04d-ab87d138a893'
  foundryUser: '53ca6127-db72-4b80-b1b0-d745d6d5456d'
}
func rid(id string) string => subscriptionResourceId('Microsoft.Authorization/roleDefinitions', id)

resource acrPull 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for (w, i) in workloads: {
  scope: acr
  name: guid(acr.id, w, 'acrpull')
  properties: { principalId: ids[i].properties.principalId, principalType: 'ServicePrincipal', roleDefinitionId: rid(role.acrPull) }
}]
resource acrPullBroker 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: acr
  name: guid(acr.id, 'broker', 'acrpull')
  properties: { principalId: idBroker.properties.principalId, principalType: 'ServicePrincipal', roleDefinitionId: rid(role.acrPull) }
}
resource aoaiUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for (a, i) in agents: {
  scope: aoai
  name: guid(aoai.id, a, 'openai')
  properties: { principalId: ids[length(services) + i].properties.principalId, principalType: 'ServicePrincipal', roleDefinitionId: rid(role.openaiUser) }
}]
resource searchRead 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for (a, i) in agents: if (empty(existingSearchName)) {
  scope: search
  name: guid(search.id, a, 'search')
  properties: { principalId: ids[length(services) + i].properties.principalId, principalType: 'ServicePrincipal', roleDefinitionId: rid(role.searchReader) }
}]
resource billingBlob 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: storage
  name: guid(storage.id, 'billing', 'blob')
  properties: { principalId: ids[indexOf(workloads, 'billing')].properties.principalId, principalType: 'ServicePrincipal', roleDefinitionId: rid(role.blobContributor) }
}
resource gatewayLaw 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: law
  name: guid(law.id, 'gateway', 'reader')
  properties: { principalId: ids[0].properties.principalId, principalType: 'ServicePrincipal', roleDefinitionId: rid(role.lawReader) }
}
resource foundryAgent 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: aoai
  name: guid(aoai.id, 'billing-insurance', 'foundry')
  properties: { principalId: ids[indexOf(workloads, 'billing-insurance')].properties.principalId, principalType: 'ServicePrincipal', roleDefinitionId: rid(role.foundryUser) }
}
// deployer: needed by secret seeding, RAG ingestion, agent evaluation
resource dKv 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: kv
  name: guid(kv.id, deployerObjectId, 'officer')
  properties: { principalId: deployerObjectId, principalType: deployerType, roleDefinitionId: rid(role.kvOfficer) }
}
resource dAoai 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: aoai
  name: guid(aoai.id, deployerObjectId, 'openai')
  properties: { principalId: deployerObjectId, principalType: deployerType, roleDefinitionId: rid(role.openaiUser) }
}
resource dFoundry 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: aoai
  name: guid(aoai.id, deployerObjectId, 'foundry')
  properties: { principalId: deployerObjectId, principalType: deployerType, roleDefinitionId: rid(role.foundryUser) }
}
resource dSearch 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for r in [role.searchContributor, role.searchService]: if (empty(existingSearchName)) {
  scope: search
  name: guid(search.id, deployerObjectId, r)
  properties: { principalId: deployerObjectId, principalType: deployerType, roleDefinitionId: rid(r) }
}]

output acrServer string = acr.properties.loginServer
output keyVault string = kv.name
output pgHost string = pg.properties.fullyQualifiedDomainName
output aoaiEndpoint string = 'https://${aoai.name}.openai.azure.com/'
output foundryEndpoint string = 'https://${aoai.name}.services.ai.azure.com/api/projects/smarthosp'
output searchEndpoint string = 'https://${empty(existingSearchName) ? search.name : existingSearchName}.search.windows.net'
output blobEndpoint string = storage.properties.primaryEndpoints.blob
output workspaceId string = law.properties.customerId
output envDomain string = cae.properties.defaultDomain
