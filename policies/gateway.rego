# METADATA
# title: Gateway permissions
# description: |
#   Decides whether a verified caller may use a route. Envoy asks before every request. Which rows
#   the caller then sees is decided by PostgreSQL.
package gateway

import rego.v1

default allow := false

# Claims come from the token that Envoy verified, not from headers a client could send.
claims := input.attributes.metadataContext.filterMetadata["envoy.filters.http.jwt_authn"].token

request := input.attributes.request.http

permissions := {
	"customer": {"customers:read", "orders:read", "questions:ask", "requests:read"},
	"support": {"customers:read", "orders:read", "questions:ask", "requests:read", "requests:decide"},
	"analyst": {"reports:read", "usage:read"},
	"kb_editor": {"documents:manage"},
	"auditor": {"audit:read", "usage:read"},
	"admin": {"usage:read"},
}

# `*` matches exactly one path segment.
routes := [
	{"method": "GET", "path": ["v1", "customers", "*"], "needs": "customers:read"},
	{"method": "GET", "path": ["v1", "customers", "*", "orders"], "needs": "orders:read"},
	{"method": "GET", "path": ["v1", "orders", "*"], "needs": "orders:read"},
	{"method": "POST", "path": ["v1", "customers", "*", "questions"], "needs": "questions:ask"},
	{"method": "GET", "path": ["v1", "questions", "*"], "needs": "questions:ask"},
	{"method": "POST", "path": ["v1", "questions", "*", "feedback"], "needs": "questions:ask"},
	{"method": "GET", "path": ["v1", "requests"], "needs": "requests:read"},
	{"method": "POST", "path": ["v1", "requests", "*", "decision"], "needs": "requests:decide"},
	{"method": "POST", "path": ["v1", "documents"], "needs": "documents:manage"},
	{"method": "GET", "path": ["v1", "documents"], "needs": "documents:manage"},
	{"method": "GET", "path": ["v1", "documents", "*"], "needs": "documents:manage"},
	{"method": "POST", "path": ["v1", "documents", "*", "decision"], "needs": "documents:manage"},
	{"method": "POST", "path": ["v1", "documents", "*", "withdrawal"], "needs": "documents:manage"},
	{"method": "GET", "path": ["v1", "reports", "sales-by-country"], "needs": "reports:read"},
	{"method": "GET", "path": ["v1", "reports", "usage"], "needs": "usage:read"},
	{"method": "GET", "path": ["v1", "audit", "events"], "needs": "audit:read"},
]

segments := split(trim_prefix(split(request.path, "?")[0], "/"), "/")

matches(pattern) if {
	count(pattern) == count(segments)
	every i, part in pattern {
		segment_matches(part, segments[i])
	}
}

segment_matches("*", segment) if segment != ""

segment_matches(part, segment) if part == segment

allow if {
	claims.sub != ""
	some route in routes
	route.method == request.method
	matches(route.path)
	route.needs in permissions[claims.app_role]
	identity_is_complete
}

# A customer token without a customer id would see nothing, so it is refused early and visibly.
identity_is_complete if claims.app_role != "customer"

identity_is_complete if {
	claims.app_role == "customer"
	regex.match(`^[1-9][0-9]{0,17}$`, claims.customer_id)
}
