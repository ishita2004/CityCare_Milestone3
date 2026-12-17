// One Container App: managed identity, Key Vault secret references, probes, scale rule, optional migration init container.
@description('CPU cores for the app container; memory is twice the number in Gi.')
param cpu string = '0.25'
param name string
param workload string
param image string
param suffix string
param environmentId string
param acrServer string
param keyVaultName string
@description('Key Vault secret name -> environment variable. The identity may read exactly these secrets.')
param kvRefs object
param env array
param external bool = false
param migrate bool = false
param readyPath string = '/ready'
param minReplicas int
param maxReplicas int = 1
param concurrency int = 40
param tags object
param envLocation string

var secretItems = items(kvRefs)

resource id 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' existing = { name: 'id-smarthosp-${workload}-${suffix}' }
resource kv 'Microsoft.KeyVault/vaults@2023-07-01' existing = { name: keyVaultName }
resource kvSecrets 'Microsoft.KeyVault/vaults/secrets@2023-07-01' existing = [for s in secretItems: { parent: kv, name: s.key }]
resource readSecret 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for (s, i) in secretItems: {
  scope: kvSecrets[i]
  name: guid(kv.id, s.key, workload)
  properties: {
    principalId: id.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '4633458b-17de-408a-b874-0445c86b69e6') // Key Vault Secrets User
  }
}]

var secretEnv = [for s in secretItems: { name: s.value, secretRef: s.key }]
var fullEnv = concat(env, secretEnv, [{ name: 'AZURE_CLIENT_ID', value: id.properties.clientId }])

resource app 'Microsoft.App/containerApps@2024-03-01' = {
  name: name
  location: envLocation
  tags: tags
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${id.id}': {} } }
  dependsOn: [readSecret]
  properties: {
    environmentId: environmentId
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: { external: external, targetPort: 8000, allowInsecure: !external, transport: 'http' }
      registries: [{ server: acrServer, identity: id.id }]
      secrets: [for s in secretItems: { name: s.key, keyVaultUrl: 'https://${keyVaultName}${environment().suffixes.keyvaultDns}/secrets/${s.key}', identity: id.id }]
    }
    template: {
      terminationGracePeriodSeconds: 30
      initContainers: migrate ? [{ name: 'migrate', image: image, command: ['python', '-m', 'common.migrate'], env: fullEnv, resources: { cpu: json('0.25'), memory: '0.5Gi' } }] : []
      containers: [{
        name: 'app'
        image: image
        env: fullEnv
        resources: { cpu: json(cpu), memory: cpu == '0.5' ? '1Gi' : '0.5Gi' }
        probes: [
          { type: 'Startup', httpGet: { path: '/health', port: 8000 }, periodSeconds: 5, failureThreshold: 30, timeoutSeconds: 4 }
          { type: 'Liveness', httpGet: { path: '/health', port: 8000 }, periodSeconds: 30, failureThreshold: 4, timeoutSeconds: 5 }
          { type: 'Readiness', httpGet: { path: readyPath, port: 8000 }, periodSeconds: 15, failureThreshold: 4, timeoutSeconds: 6 }
        ]
      }]
      scale: { minReplicas: minReplicas, maxReplicas: max(maxReplicas, 1), rules: [{ name: 'http', http: { metadata: { concurrentRequests: string(concurrency) } } }] }
    }
  }
}
output fqdn string = app.properties.configuration.ingress.fqdn
output revision string = app.properties.latestRevisionName
