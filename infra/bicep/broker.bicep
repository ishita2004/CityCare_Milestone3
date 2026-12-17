// Microsoft's Service Bus emulator (+ its SQL Server) as an internal TCP app. Used because the subscription does not allow the
// Microsoft.ServiceBus provider. servicebus.bicep is the managed equivalent: same topology, same SDK, other connection setting.
param suffix string
param imageTag string
param computeLocation string = 'centralus'
param replicas int = 1
@secure()
param sqlPassword string
var acrServer = 'acrsmarthosp${suffix}.azurecr.io'
resource cae 'Microsoft.App/managedEnvironments@2024-03-01' existing = { name: 'cae-smarthosp-cus-${suffix}' }
resource id 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' existing = { name: 'id-smarthosp-broker-${suffix}' }
resource app 'Microsoft.App/containerApps@2024-03-01' = {
  name: 'shp-broker'
  location: computeLocation
  tags: { project: 'smart-hospital', milestone: '3', data: 'synthetic' }
  identity: { type: 'UserAssigned', userAssignedIdentities: { '${id.id}': {} } }
  properties: {
    environmentId: cae.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: { external: false, transport: 'tcp', targetPort: 5672, exposedPort: 5672 }
      registries: [{ server: acrServer, identity: id.id }]
      secrets: [{ name: 'sql-password', value: sqlPassword }]
    }
    template: {
      containers: [
        { name: 'sql', image: 'mcr.microsoft.com/mssql/server:2022-latest', resources: { cpu: json('1.0'), memory: '2.25Gi' }
          env: [{ name: 'ACCEPT_EULA', value: 'Y' }, { name: 'MSSQL_SA_PASSWORD', secretRef: 'sql-password' }, { name: 'MSSQL_MEMORY_LIMIT_MB', value: '1536' }] }
        { name: 'emulator', image: '${acrServer}/broker:${imageTag}', resources: { cpu: json('0.5'), memory: '0.75Gi' }
          env: [{ name: 'ACCEPT_EULA', value: 'Y' }, { name: 'SQL_SERVER', value: '127.0.0.1' }, { name: 'MSSQL_SA_PASSWORD', secretRef: 'sql-password' }, { name: 'SQL_WAIT_INTERVAL', value: '30' }] }
      ]
      scale: { minReplicas: replicas, maxReplicas: 1 }
    }
  }
}
