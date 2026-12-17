# SmartLoan troubleshooting and recovery

Production: Apache -> Gunicorn 127.0.0.1:5001 -> PostgreSQL.
Lab: Nginx 127.0.0.1:8080 -> lab app 127.0.0.1:5002.
Test controlled failures on lab services or config copies only.

## Application: health endpoint fails
Check:
  systemctl is-active loan-approval.service
  curl -i --max-time 5 http://127.0.0.1:5001/api/health
  sudo journalctl -u loan-approval.service -n 50 --no-pager
Recovery: Fix the error shown in the journal, then restart the service
and require HTTP 200. Do not restart before recording the error.

## Linux: service fails to start
Check:
  systemctl status smartloan-process-lab.service --no-pager
  sudo journalctl -u smartloan-process-lab.service -n 50 --no-pager
Recovery: Correct the reported unit, working directory, permissions,
or application error. Run sudo systemctl daemon-reload after unit edits,
then start the lab service and verify its status.

## Nginx lab: HTTP 502 or config error
Check:
  sudo nginx -t -c /etc/nginx/smartloan-lab.conf
  systemctl is-active smartloan-nginx-lab.service
  curl -i --max-time 5 http://127.0.0.1:5002/api/health
  curl -i --max-time 5 http://127.0.0.1:8080/api/health
  sudo tail -n 30 /var/log/nginx/smartloan-lab-error.log
Recovery: Confirm proxy_pass targets 127.0.0.1:5002 and the lab app
is active. Test Nginx syntax before restarting the lab proxy.

## Networking: connection refused or timeout
Check listening ports with sudo ss -ltnp.
Check the destination host and port, then test locally with curl.
Connection refused usually means nothing is listening at that address.
For external access, verify DNS and the EC2 security group rules for
80/443; keep SSH restricted to the approved IP range.

## Database: application cannot connect
Check:
  systemctl is-active postgresql.service
  sudo -u postgres pg_isready
  sudo journalctl -u postgresql.service -n 50 --no-pager
Recovery: Check the configured host and port (local PostgreSQL uses
127.0.0.1:5432), credentials stored securely, and database service.
Never paste passwords into this guide.

## AWS and CloudWatch
If metrics or logs disappear, check EC2 instance status, region
(ap-southeast-2), attached IAM role, and CloudWatch agent status:
  sudo /opt/aws/amazon-cloudwatch-agent/bin/amazon-cloudwatch-agent-ctl -a status
The application log group is /smartloan/application.
If disk data is lost, recover from a verified backup or snapshot.
Do not format a volume restored from a snapshot.

## Recovery verification
  systemctl is-active loan-approval.service httpd.service postgresql.service
  curl -i --max-time 5 http://127.0.0.1:5001/api/health
  curl -I https://smartloan.duckdns.org/api/health

## Tested Nginx config recovery
A test copy containing "lab_invalid_directive" failed nginx -t with
exit code 1 and reported the file and line number. The live proxy
continued returning HTTP 200. Inspect the reported line, correct the
test copy, and rerun nginx -t. Apply a configuration change to a
running service only after its syntax test succeeds.

## Tested lab app outage and startup timing
Stopping smartloan-process-lab.service made direct port 5002 return HTTP
000 and the Nginx proxy return HTTP 502. After starting the service,
systemctl reported active before the proxy recovered. Do not treat
"active" alone as recovery. Check direct HTTP 200 on port 5002 first,
then HTTP 200 through the proxy on port 8080. If either remains broken,
inspect the lab service journal and Nginx error log.
