// Target shape for P28 on Azure. Not validated or deployed in this environment; review before use.
// Container Apps runs the API image; the UI is a second app. PostgreSQL Flexible Server holds the
// tasks, leases, fenced writes and audit tables. Secrets come from Key Vault references, not from source.
param prefix string = 'p28'
param location string = resourceGroup().location
@description('Container image for the API (built from backend/Dockerfile)')
param apiImage string
@description('Container image for the UI (built from frontend/Dockerfile)')
param uiImage string
@secure()
param postgresAdminPassword string

resource db 'Microsoft.DBforPostgreSQL/flexibleServers@2023-12-01-preview' = {
  name: '${prefix}-pg'
  location: location
  sku: { name: 'Standard_B1ms', tier: 'Burstable' }
  properties: {
    version: '16'
    administratorLogin: 'p28admin'
    administratorLoginPassword: postgresAdminPassword
    storage: { storageSizeGB: 32 }
  }
}

resource env 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: '${prefix}-env'
  location: location
  properties: {}
}

resource api 'Microsoft.App/containerApps@2024-03-01' = {
  name: '${prefix}-api'
  location: location
  properties: {
    managedEnvironmentId: env.id
    configuration: { ingress: { external: false, targetPort: 8000 } }
    template: {
      containers: [
        {
          name: 'api'
          image: apiImage
          env: [
            { name: 'MAX_LEASE_SECONDS', value: '120' }
            { name: 'DEFAULT_LEASE_SECONDS', value: '10' }
          ]
        }
      ]
      scale: { minReplicas: 1, maxReplicas: 3 }
    }
  }
}

resource ui 'Microsoft.App/containerApps@2024-03-01' = {
  name: '${prefix}-ui'
  location: location
  properties: {
    managedEnvironmentId: env.id
    configuration: { ingress: { external: true, targetPort: 8080 } }
    template: { containers: [ { name: 'ui', image: uiImage, env: [ { name: 'BACKEND_UPSTREAM', value: 'http://${api.properties.configuration.ingress.fqdn}' } ] } ] }
  }
}
