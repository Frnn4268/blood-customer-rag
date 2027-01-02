{{/* Labels of every object. Call it with (dict "name" "api" "root" $). */}}
{{- define "labels" -}}
app.kubernetes.io/name: {{ .name }}
app.kubernetes.io/instance: {{ .root.Release.Name }}
app.kubernetes.io/part-of: {{ .root.Chart.Name }}
app.kubernetes.io/version: {{ .root.Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .root.Release.Service }}
{{- end }}

{{- define "selector" -}}
app.kubernetes.io/name: {{ .name }}
app.kubernetes.io/instance: {{ .root.Release.Name }}
{{- end }}

{{/* What every pod has in common. Call it with (dict "user" 65532). */}}
{{- define "pod" -}}
automountServiceAccountToken: false
enableServiceLinks: false
securityContext:
  runAsNonRoot: true
  runAsUser: {{ .user }}
  runAsGroup: {{ .user }}
  fsGroup: {{ .user }}
  fsGroupChangePolicy: OnRootMismatch
  seccompProfile: { type: RuntimeDefault }
{{- end }}

{{- define "container" -}}
securityContext:
  allowPrivilegeEscalation: false
  readOnlyRootFilesystem: true
  capabilities: { drop: [ALL] }
{{- end }}

{{/* Copies of one service on different machines. Call it with (dict "name" "api" "root" $). */}}
{{- define "spread" -}}
topologySpreadConstraints:
  - maxSkew: 1
    topologyKey: kubernetes.io/hostname
    whenUnsatisfiable: ScheduleAnyway
    labelSelector: { matchLabels: { {{- include "selector" . | fromYaml | toJson | trimPrefix "{" | trimSuffix "}" -}} } }
  - maxSkew: 1
    topologyKey: topology.kubernetes.io/zone
    whenUnsatisfiable: ScheduleAnyway
    labelSelector: { matchLabels: { {{- include "selector" . | fromYaml | toJson | trimPrefix "{" | trimSuffix "}" -}} } }
{{- end }}

{{/* Files of several secrets in one folder. Call it with a list of (dict "secret" "x" "keys" (list "a" "b")). */}}
{{- define "secrets" -}}
- name: secrets
  projected:
    defaultMode: 0440
    sources:
      - configMap: { name: database-ca }
      {{- range . }}
      - secret:
          name: {{ .secret }}
          items:
            {{- range .keys }}
            - { key: {{ . }}, path: {{ . }} }
            {{- end }}
      {{- end }}
{{- end }}

{{/* Replaces a text that has to be there exactly once, so that a changed file cannot be deployed half adapted. */}}
{{- define "adapt" -}}
{{- $text := .text }}
{{- range .changes }}
{{- if ne (len (splitList .from $text)) 2 }}{{ fail (printf "%s: expected exactly one %q" $.file .from) }}{{ end }}
{{- $text = replace .from .to $text }}
{{- end }}
{{- $text }}
{{- end }}

{{/* Who receives traces and metrics: our own collector, one of the owner, or nobody. */}}
{{- define "collector" -}}
{{ ternary "collector" .Values.telemetry.collector .Values.telemetry.enabled }}
{{- end }}

{{/*
The configuration of the gateway: the file that Compose uses and the tests attack, with the parts that depend on the
environment changed. It is JSON, which Envoy reads too, because Helm writes large numbers in YAML as 1e+06.
*/}}
{{- define "gateway.config" -}}
{{- $config := .Files.Get "files/envoy.yaml" | fromYaml }}
{{- $chain := index (index $config.static_resources.listeners 0).filter_chains 0 }}
{{- $http := (index $chain.filters 0).typed_config }}
{{- if .Values.gateway.trustedProxies }}
{{- $_ := set $http "xff_num_trusted_hops" (int .Values.gateway.trustedProxies) }}
{{- end }}

{{- /* The API documentation is only for local use. */}}
{{- $host := index $http.route_config.virtual_hosts 0 }}
{{- $routes := list }}
{{- range $host.routes }}
{{- if not (or (hasPrefix "/docs" (default "" .match.path)) (hasPrefix "/docs" (default "" .match.prefix))) }}
{{- $routes = append $routes . }}
{{- end }}
{{- end }}
{{- $_ := set $host "routes" $routes }}

{{- $keys := urlParse .Values.identity.jwksUri }}
{{- $found := false }}
{{- range $http.http_filters }}
{{- if eq .name "envoy.filters.http.jwt_authn" }}
{{- $provider := .typed_config.providers.keycloak }}
{{- $_ := set $provider "issuer" $.Values.identity.issuer }}
{{- $_ := set $provider.remote_jwks.http_uri "uri" $.Values.identity.jwksUri }}
{{- $rules := list }}
{{- range .typed_config.rules }}
{{- if ne (default "" .match.path_separated_prefix) "/docs" }}{{ $rules = append $rules . }}{{ end }}
{{- end }}
{{- $_ := set .typed_config "rules" $rules }}
{{- $found = true }}
{{- end }}
{{- end }}
{{- if not $found }}{{ fail "envoy.yaml: the filter that verifies tokens is missing" }}{{ end }}

{{- $clusters := list }}
{{- range $config.static_resources.clusters }}
{{- if eq .name "identity" }}
{{- $name := splitList ":" $keys.host | first }}
{{- $port := splitList ":" $keys.host | rest | first | default "443" | int }}
{{- $tls := dict "@type" "type.googleapis.com/envoy.extensions.transport_sockets.tls.v3.UpstreamTlsContext" "sni" $name "common_tls_context" (dict "validation_context" (dict "trusted_ca" (dict "filename" (ternary "/etc/envoy/identity-ca.crt" "/etc/ssl/certs/ca-certificates.crt" (ne $.Values.identity.ca ""))) "match_typed_subject_alt_names" (list (dict "san_type" "DNS" "matcher" (dict "exact" $name))))) }}
{{- $_ := set . "transport_socket" (dict "name" "envoy.transport_sockets.tls" "typed_config" $tls) }}
{{- $_ := set . "load_assignment" (dict "cluster_name" "identity" "endpoints" (list (dict "lb_endpoints" (list (dict "endpoint" (dict "address" (dict "socket_address" (dict "address" $name "port_value" $port)))))))) }}
{{- $clusters = append $clusters . }}
{{- else if eq .name "collector" }}
{{- if (include "collector" $) }}
{{- $_ := set . "load_assignment" (dict "cluster_name" "collector" "endpoints" (list (dict "lb_endpoints" (list (dict "endpoint" (dict "address" (dict "socket_address" (dict "address" (include "collector" $) "port_value" 4317)))))))) }}
{{- $clusters = append $clusters . }}
{{- end }}
{{- else if ne .name "docs" }}
{{- $clusters = append $clusters . }}
{{- end }}
{{- end }}
{{- $_ := set $config.static_resources "clusters" $clusters }}
{{- if not (include "collector" .) }}
{{- $_ := unset $config "stats_sinks" }}
{{- $_ := unset $http "tracing" }}
{{- end }}
{{- toPrettyJson $config }}
{{- end }}
