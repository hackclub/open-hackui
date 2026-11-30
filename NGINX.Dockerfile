FROM nginx:alpine

# Pull in patched Alpine packages the base image has not picked up yet (clears fixable CVEs)
RUN apk upgrade --no-cache

COPY nginx-proxy.conf.template /etc/nginx/templates/default.conf.template
COPY manifest.json /usr/share/nginx/html/manifest.json
