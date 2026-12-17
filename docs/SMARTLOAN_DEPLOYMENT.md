# SmartLoan AWS deployment

## Architecture
Browser -> smartloan.duckdns.org -> EC2 (ports 80/443)
-> Apache httpd -> Gunicorn (127.0.0.1:5001)
-> Flask application -> PostgreSQL (127.0.0.1:5432, smartloan_db)

## Components
- Region: ap-southeast-2 (Sydney)
- Instance: i-00e05c1bbc42fa76a, Amazon Linux 2023
- App directory: /home/ec2-user/-Loan-Approval-Prediction-System-
- App service: /etc/systemd/system/loan-approval.service
- Apache HTTP config: /etc/httpd/conf.d/loan-approval.conf
- Apache HTTPS config: /etc/httpd/conf.d/loan-approval-le-ssl.conf
- HTTPS certificate: Certbot
- CloudWatch logs: /smartloan/application (one-week retention)
- Database backup: /mnt/smartloan-recovery-lab/db-backups/smartloan_db.dump

## Deployment checklist
1. Place the code in the app directory and install its requirements in venv.
2. Configure PostgreSQL and the app service environment securely.
3. Start postgresql.service and loan-approval.service.
4. Configure Apache to proxy ports 80/443 to 127.0.0.1:5001.
5. Point DNS to EC2 and configure HTTPS with Certbot.
6. Verify:
   sudo httpd -t
   systemctl is-active postgresql.service loan-approval.service httpd.service
   curl -fsS http://127.0.0.1:5001/api/health
   curl -I https://smartloan.duckdns.org/api/health

Keep passwords and tokens out of this document.

## Verify the proxy port
Before changing or restarting Apache, compare its actual ProxyPass target
with the Gunicorn port in this document:
  sudo grep -h 'ProxyPass /' /etc/httpd/conf.d/loan-approval*.conf
  sudo ss -ltnp | grep ':5001'
  curl -fsS http://127.0.0.1:5001/api/health

All three checks must point to port 5001. If the documented port differs,
correct the documentation. If Apache differs, test the configuration with
sudo httpd -t before applying a reviewed configuration change.
