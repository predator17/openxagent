{{/* Common labels */}}
{{- define "pred17ator.labels" -}}
app.kubernetes.io/name: pred17ator
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end -}}
