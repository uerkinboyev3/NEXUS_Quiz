# NEXUS Quiz — VPS Deployment

Ubuntu VPS uchun tayyorlash yo'riqnomasi.

## 1. Serverga ulanish
ssh USER@SERVER_IP

## 2. Kerakli dasturlar
sudo apt update
sudo apt install -y python3 python3-venv python3-pip git

## 3. Loyiha papkasi
sudo adduser --system --group --home /opt/nexus-quiz --no-create-home nexus
sudo mkdir -p /opt/nexus-quiz
sudo chown nexus:nexus /opt/nexus-quiz

## 4. Loyihani serverga joylashtirish
GitHub repository manzilini tayyorlaganingizdan keyin clone qiling.

## 5. Virtual environment
cd /opt/nexus-quiz
sudo -u nexus python3 -m venv .venv
sudo -u nexus .venv/bin/pip install -r requirements.txt

## 6. Muhit sozlamalari
.env faylini serverda yarating.
BOT_TOKEN, GEMINI_API_KEY va OWNER_TELEGRAM_ID qiymatlarini kiriting.
Maxfiy kalitlarni hech kimga yubormang.

## 7. Systemd xizmatini o'rnatish
sudo cp deploy/nexus-quiz.service /etc/systemd/system/nexus-quiz.service
sudo systemctl daemon-reload
sudo systemctl enable --now nexus-quiz

## 8. Holat va loglar
sudo systemctl status nexus-quiz
sudo journalctl -u nexus-quiz -f
