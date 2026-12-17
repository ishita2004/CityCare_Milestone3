// Managed Service Bus with the same topology as the emulator. Not deployed here: the Microsoft.ServiceBus provider is not
// registered in this subscription. To switch: deploy this file, set SERVICEBUS_NAMESPACE instead of the connection string.
param suffix string
param location string = resourceGroup().location
@description('Principal ids that may send and receive.')
param principalIds array = []
var topology = loadJsonContent('../../events/topology.json')
var topics = items(topology.topics)
var consumers = union(flatten(map(topics, t => t.value)), [])
var subs = flatten(map(topics, t => map(t.value, c => { topic: t.key, consumer: c })))
resource ns 'Microsoft.ServiceBus/namespaces@2022-10-01-preview' = {
  name: 'sb-smarthosp-${suffix}'
  location: location
  sku: { name: 'Standard', tier: 'Standard' }
  properties: { disableLocalAuth: true }
}
resource inbox 'Microsoft.ServiceBus/namespaces/queues@2022-10-01-preview' = [for c in consumers: {
  parent: ns
  name: 'inbox-${c}'
  properties: { maxDeliveryCount: topology.max_delivery_count, lockDuration: topology.lock_duration, defaultMessageTimeToLive: topology.ttl, deadLetteringOnMessageExpiration: true }
}]
resource topic 'Microsoft.ServiceBus/namespaces/topics@2022-10-01-preview' = [for t in topics: { parent: ns, name: t.key, properties: { defaultMessageTimeToLive: topology.ttl } }]
resource sub 'Microsoft.ServiceBus/namespaces/topics/subscriptions@2022-10-01-preview' = [for s in subs: {
  name: '${ns.name}/${s.topic}/${s.consumer}'
  dependsOn: [topic, inbox]
  properties: { forwardTo: 'inbox-${s.consumer}', maxDeliveryCount: topology.max_delivery_count }
}]
resource owner 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for p in principalIds: {
  scope: ns
  name: guid(ns.id, p, 'data-owner')
  properties: { principalId: p, principalType: 'ServicePrincipal', roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '090c5cfd-751d-490a-894a-3ce6f1109419') }
}]
