# NEXUS Quiz — VPS Deployment

## Server talablari
- Ubuntu 24.04 LTS (Python 3.12)
- Python >=3.11 va <3.16
- Git
- Internet ulanishi

Ubuntu 24.04 tizimidagi Python 3.12 tavsiya etiladi.

## 1. Serverga ulanish
ssh USER@SERVER_IP

## 2. Kerakli dasturlar
sudo apt update
sudo apt install -y git openssh-client python3 python3-venv python3-pip

python3 --version

## 3. Xizmat foydalanuvchisi
sudo useradd --system --create-home --home-dir /home/nexus --shell /usr/sbin/nologin --user-group nexus
sudo mkdir -p /opt/nexus-quiz
sudo chown nexus:nexus /opt/nexus-quiz

## 4. Private GitHub repository ulash
Repository:
https://github.com/uerkinboyev3/NEXUS_Quiz

Nexus foydalanuvchisi uchun SSH deploy key yarating:

sudo -H -u nexus mkdir -p /home/nexus/.ssh
sudo chmod 700 /home/nexus/.ssh
sudo -H -u nexus ssh-keygen -t ed25519 -C "nexus-quiz-deploy" -f /home/nexus/.ssh/id_ed25519

Public key:
sudo cat /home/nexus/.ssh/id_ed25519.pub

Public key'ni GitHub repository Settings -> Deploy keys bo'limiga
Read-only access bilan qo'shing.

## 5. Loyihani yuklash
sudo -H -u nexus git clone --branch feature/subscription-engine git@github.com:uerkinboyev3/NEXUS_Quiz.git /opt/nexus-quiz

## 6. Virtual environment
sudo -H -u nexus python3 -m venv /opt/nexus-quiz/.venv

sudo -H -u nexus /opt/nexus-quiz/.venv/bin/pip install --upgrade pip

sudo -H -u nexus /opt/nexus-quiz/.venv/bin/pip install -r /opt/nexus-quiz/requirements.txt

## 7. Maxfiy sozlamalar
sudo -H -u nexus nano /opt/nexus-quiz/.env

Quyidagi qiymatlarni kiriting:
BOT_TOKEN=
GEMINI_API_KEY=
OWNER_TELEGRAM_ID=

Ruxsatlarni himoyalash:
sudo chown nexus:nexus /opt/nexus-quiz/.env
sudo chmod 600 /opt/nexus-quiz/.env

Maxfiy kalitlarni GitHub yoki chatga joylamang.

## 8. Systemd xizmatini o'rnatish
sudo cp /opt/nexus-quiz/deploy/nexus-quiz.service /etc/systemd/system/nexus-quiz.service

sudo systemctl daemon-reload
sudo systemctl enable --now nexus-quiz

## 9. Holatni tekshirish
sudo systemctl status nexus-quiz
sudo journalctl -u nexus-quiz -n 100 --no-pager

## 10. Yangi versiyani yangilash
sudo systemctl stop nexus-quiz
sudo -H -u nexus git -C /opt/nexus-quiz pull --ff-only
sudo -H -u nexus /opt/nexus-quiz/.venv/bin/pip install -r /opt/nexus-quiz/requirements.txt
sudo systemctl restart nexus-quiz
sudo systemctl status nexus-quiz

Eslatma:
- .env va SQLite bazasining backup nusxalarini saqlang.
- Serverga maxfiy kalitlarni oshkor qilmang.
- Avval sinovdan o'tkazing, keyin real foydalanuvchilarga ishga tushiring.
