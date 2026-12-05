# VPS Setup, Security Hardening & Static IP Guide

## 1. VPS Provisioning
- Provision a Linux VPS (Ubuntu 24.04 LTS, 4 vCPU / 8 GB RAM / 80 GB SSD) with a **STATIC IPv4 address** in a low-latency region near Binance (e.g., Tokyo `ap-northeast-1` or Singapore `ap-southeast-1`).
- Record the static IP — you will whitelist **only** this IP on your Binance `trading` and `readonly` API keys.
- Provision a **separate** small VPS (different provider/region) with its own static IP for `deadmans_switch/` and whitelist that IP on your restricted `emergency` API key.

## 2. OS Security, SSH Key-Only & Firewall
```bash
# Create non-root operator user
adduser trader && usermod -aG sudo,docker trader

# Harden SSH (disable root login & password auth)
sudo sed -i 's/^#*PermitRootLogin.*/PermitRootLogin no/' /etc/ssh/sshd_config
sudo sed -i 's/^#*PasswordAuthentication.*/PasswordAuthentication no/' /etc/ssh/sshd_config
sudo systemctl restart ssh

# UFW Firewall: allow ONLY SSH, HTTP (Let's Encrypt challenge), HTTPS
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow 22/tcp
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable

# NTP time sync (critical: clock drift > 500ms pauses entries)
sudo apt-get update && sudo apt-get install -y chrony
sudo systemctl enable --now chrony
chronyc tracking
```

## 3. SSL Certificate via Let's Encrypt
```bash
sudo apt-get install -y certbot
sudo certbot certonly --standalone -d trader.yourdomain.com --agree-tos -m you@yourdomain.com
# Add auto-renew cron:
# 0 3 * * * certbot renew --quiet --deploy-hook "docker compose -f /opt/ai-futures-trader/docker-compose.yml exec nginx nginx -s reload"
```

## 4. Generate SPKI Pin for Android APK Certificate Pinning
```bash
openssl x509 -in /etc/letsencrypt/live/trader.yourdomain.com/cert.pem -pubkey -noout \
  | openssl pkey -pubin -outform der \
  | openssl dgst -sha256 -binary \
  | openssl enc -base64
```
Paste the resulting pin into `android/app/build.gradle.kts` (`CERT_PIN_SHA256`) and `android/app/src/main/res/xml/network_security_config.xml`.

## 5. Generate Secrets & Deploy
```bash
# Generate 32-byte AES-256-GCM master key
python3 -c "import os,base64; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"

# Generate TOTP secret
python3 -c "import pyotp; print(pyotp.random_base32())"

# Generate admin password hash
PYTHONPATH=backend/src python3 -c "from trading_system.security.auth import hash_password; print(hash_password('YOUR_STRONG_PASSWORD'))"

# Install systemd auto-start unit
sudo cp infra/systemd/trading-system.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now trading-system.service
```

## 6. Daily Encrypted Off-Box Backups & Monthly Restore Test
Add to root crontab (`crontab -e`):
```cron
0 2 * * * BACKUP_PASSPHRASE="$(cat /root/.backup_passphrase)" OFFBOX_TARGET="remote:trader-backups" /opt/ai-futures-trader/infra/backup/backup_encrypted.sh
0 4 1 * * BACKUP_PASSPHRASE="$(cat /root/.backup_passphrase)" /opt/ai-futures-trader/infra/backup/restore_test.sh $(ls -t /var/backups/ai-futures-trader/*.sql.gz.enc | head -n 1)
```

## 7. Binance API Key Configuration
Create **three separate keys** (never reuse one key for everything):
1. **Trading Key**: Enable Futures ONLY. **Disable Withdrawals**. Restrict to trading VPS static IP.
2. **Read-Only Key**: Read-only permission. Restrict to trading VPS static IP.
3. **Emergency Key** (for Dead-Man's Switch host ONLY): Enable Futures ONLY. **Disable Withdrawals**. Restrict to dead-man's switch static IP.
