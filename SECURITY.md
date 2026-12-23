# Security model

This project is for trusted operators monitoring infrastructure they own or administer. Treat every report, pseudonymous node identifier, and viewing credential as sensitive. A view token grants access to the whole instance; there is no tenant isolation. Use separate instances for different audiences.

- Start on loopback. For remote use, put the service behind a trusted HTTPS reverse proxy, restrict the backend listener, and firewall ingress. Expose only the intended routes. Do not send bearer credentials to plain HTTP on remote hosts.
- The view and ingestion credentials are independent. Do not store them in a repository, URL, screenshot, shell history, web page, or support ticket. Use the private local token files or a secret manager. To rotate, stop the instance, replace the relevant environment secret or private token file, then restart.
- Send only anonymous resource percentages, endpoint aliases, timestamps, enum values and optional byte counts. Do not send real IPs, hostnames, usernames, payloads, request headers, URLs, topology from a private environment, or customer content. Filtering does not turn sensitive human-readable labels into anonymous data.
- The topology is an application-layer model, not a packet capture. The fixed checks do not run commands against user-supplied hosts or contact third-party services. No model calls, spending or cloud-object writes are part of the program.
- Report vulnerabilities privately to the repository maintainer. Keep secrets and identifying infrastructure details out of public issues. Always verify the exact contents of an archive before sharing.
