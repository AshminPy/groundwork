output "namespace" {
  description = "Created namespace."
  value       = module.namespace.name
}

output "database_connection_name" {
  description = "Cloud SQL connection name."
  value       = module.database.connection_name
}
