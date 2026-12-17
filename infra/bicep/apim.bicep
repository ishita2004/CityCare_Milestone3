// Managed API gateway with the same policies as services/gateway. Not deployed here: the Microsoft.ApiManagement provider is not
// registered in this subscription. Consumption tier, so it costs nothing while idle.
param suffix string
param location string = resourceGroup().location
param publisherEmail string
param backendUrl string
param identityUrl string
resource apim 'Microsoft.ApiManagement/service@2023-05-01-preview' = {
  name: 'apim-smarthosp-${suffix}'
  location: location
  sku: { name: 'Consumption', capacity: 0 }
  properties: { publisherEmail: publisherEmail, publisherName: 'Smart Hospital' }
}
resource api 'Microsoft.ApiManagement/service/apis@2023-05-01-preview' = {
  parent: apim
  name: 'smart-hospital-v1'
  properties: { displayName: 'Smart Hospital', path: 'v1', protocols: ['https'], serviceUrl: backendUrl, subscriptionRequired: false }
}
resource ops 'Microsoft.ApiManagement/service/apis/operations@2023-05-01-preview' = [for m in ['GET', 'POST', 'PUT', 'PATCH']: {
  parent: api
  name: 'all-${toLower(m)}'
  properties: { displayName: m, method: m, urlTemplate: '/*' }
}]
resource policy 'Microsoft.ApiManagement/service/apis/policies@2023-05-01-preview' = {
  parent: api
  name: 'policy'
  properties: {
    format: 'rawxml'
    value: replace('''<policies><inbound><base />
<choose><when condition="@(context.Request.Url.Path.Contains("auth/service-token"))"><return-response><set-status code="404" reason="Not Found" /></return-response></when>
<when condition="@(!context.Request.Url.Path.EndsWith("auth/login") && !context.Request.Url.Path.EndsWith("platform-alerts/webhook"))">
<validate-jwt header-name="Authorization" require-scheme="Bearer" failed-validation-httpcode="401"><openid-config url="__IDENTITY__/.well-known/openid-configuration" /><audiences><audience>smart-hospital</audience></audiences><issuers><issuer>smart-hospital-identity</issuer></issuers></validate-jwt></when></choose>
<rate-limit calls="600" renewal-period="60" />
<set-header name="x-correlation-id" exists-action="skip"><value>@("c-" + context.RequestId.ToString("N").Substring(0, 12))</value></set-header>
</inbound><backend><forward-request timeout="75" /></backend><outbound><base /></outbound><on-error><base /></on-error></policies>''', '__IDENTITY__', identityUrl)
  }
}
output identityMetadata string = identityUrl
