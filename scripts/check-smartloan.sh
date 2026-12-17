#!/usr/bin/env bash

failed=0

for service in loan-approval.service httpd.service postgresql.service; do
  if systemctl is-active --quiet "$service"; then
    echo "OK: $service is active"
  else
    echo "FAIL: $service is not active"
    failed=1
  fi
done

http_code=$(curl -sS --max-time 5 -o /dev/null -w '%{http_code}' \
  http://127.0.0.1:5001/api/health)

if [[ "$http_code" == "200" ]]; then
  echo "OK: SmartLoan health endpoint returned HTTP 200"
else
  echo "FAIL: SmartLoan health endpoint returned HTTP $http_code"
  failed=1
fi

exit "$failed"
