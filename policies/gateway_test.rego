package gateway_test

import data.gateway
import rego.v1

roles := {"customer", "support", "analyst", "kb_editor", "auditor", "admin"}

# The full matrix. A route or role that is missing here fails `test_matrix_covers_every_route`.
expected := {
	["GET", "/v1/customers/1"]: {"customer", "support"},
	["GET", "/v1/customers/1/orders"]: {"customer", "support"},
	["GET", "/v1/orders/O1"]: {"customer", "support"},
	["POST", "/v1/customers/1/questions"]: {"customer", "support"},
	["GET", "/v1/questions/Q1"]: {"customer", "support"},
	["POST", "/v1/questions/Q1/feedback"]: {"customer", "support"},
	["GET", "/v1/requests"]: {"customer", "support"},
	["POST", "/v1/requests/R1/decision"]: {"support"},
	["POST", "/v1/documents"]: {"kb_editor"},
	["GET", "/v1/documents"]: {"kb_editor"},
	["GET", "/v1/documents/D1"]: {"kb_editor"},
	["POST", "/v1/documents/D1/decision"]: {"kb_editor"},
	["POST", "/v1/documents/D1/withdrawal"]: {"kb_editor"},
	["GET", "/v1/reports/sales-by-country"]: {"analyst"},
	["GET", "/v1/reports/usage"]: {"analyst", "auditor", "admin"},
	["GET", "/v1/audit/events"]: {"auditor"},
}

ask(method, path, claims) := {"attributes": {
	"request": {"http": {"method": method, "path": path}},
	"metadataContext": {"filterMetadata": {"envoy.filters.http.jwt_authn": {"token": claims}}},
}}

token(role) := {"sub": "u1", "app_role": role, "customer_id": "1"}

test_matrix if {
	every route, allowed in expected {
		every role in roles {
			decision := gateway.allow with input as ask(route[0], route[1], token(role))
			decision == (role in allowed)
		}
	}
}

test_matrix_covers_every_route if {
	count(expected) == count(gateway.routes)
	object.keys(gateway.permissions) == roles
}

test_query_does_not_change_the_decision if {
	gateway.allow with input as ask("GET", "/v1/customers/1/orders?limit=5", token("customer"))
	not gateway.allow with input as ask("GET", "/v1/audit/events?x=/v1/customers/1", token("customer"))
}

test_other_methods_are_refused if {
	every method in {"POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "get", ""} {
		not gateway.allow with input as ask(method, "/v1/customers/1", token("customer"))
		not gateway.allow with input as ask(method, "/v1/questions/Q1", token("customer"))
	}
}

test_unknown_paths_are_refused if {
	every path in {
		"/", "", "/v1", "/v1/customers", "/v1/customers/", "/v1/customers/1/", "/v1/customers/1/orders/",
		"/v1/customers//orders", "//v1/customers/1", "/V1/customers/1", "/v1/customers/1/../2", "/v2/customers/1",
		"/health/ready",
	} {
		not gateway.allow with input as ask("GET", path, token("customer"))
	}
}

test_incomplete_tokens_are_refused if {
	every claims in [
		{},
		{"sub": "u1"},
		{"app_role": "support"},
		{"sub": "", "app_role": "support"},
		{"sub": "u1", "app_role": "root"},
		{"sub": "u1", "app_role": ["support"]},
		{"sub": "u1", "app_role": "customer"},
		{"sub": "u1", "app_role": "customer", "customer_id": ""},
		{"sub": "u1", "app_role": "customer", "customer_id": "0"},
		{"sub": "u1", "app_role": "customer", "customer_id": "1 OR 1=1"},
		{"sub": "u1", "app_role": "customer", "customer_id": 1},
	] {
		not gateway.allow with input as ask("GET", "/v1/customers/1", claims)
	}
}

test_headers_are_ignored if {
	forged := {"attributes": {"request": {"http": {
		"method": "GET", "path": "/v1/audit/events",
		"headers": {"x-auth-role": "auditor", "x-auth-subject": "x"},
	}}}}
	not gateway.allow with input as forged
}

test_empty_input_is_refused if not gateway.allow with input as {}
