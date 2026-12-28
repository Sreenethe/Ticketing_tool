from email.message import EmailMessage
import smtplib

SMTP_EMAIL = "sreenethe13@gmail.com"
SMTP_APP_PASSWORD = "yfgj bvln jhsx nlgu"


def send_approval_email(to_email: str, user_name: str, role: str):
  msg = EmailMessage()
  msg["Subject"] = "Ticketing Tool Access Approved"
  msg["From"] = SMTP_EMAIL
  msg["To"] = to_email
  msg.set_content(
      f"Hi {user_name},\n\n"
      f"Your access request has been approved by the Admin.\n"
      f"Assigned Role: {role}\n\n"
      f"You can now log in to your dashboard at: http://localhost:5173\n"
  )
  with smtplib.SMTP_SSL("https://gmail.com", 465) as smtp:
    smtp.login(SMTP_EMAIL, SMTP_APP_PASSWORD)
    smtp.send_message(msg)


def send_rejection_email(to_email: str, user_name: str, reason: str):
  msg = EmailMessage()
  msg["Subject"] = "Ticketing Tool Access Request Rejected"
  msg["From"] = SMTP_EMAIL
  msg["To"] = to_email
  msg.set_content(
      f"Hi {user_name},\n\n"
      f"Your access request for the Ticketing Tool was rejected by the Admin.\n"
      f"Reason for rejection: {reason}\n\n"
      f"If you believe this was a mistake, please contact your administrator.\n"
  )
  with smtplib.SMTP_SSL("https://gmail.com", 465) as smtp:
    smtp.login(SMTP_EMAIL, SMTP_APP_PASSWORD)
    smtp.send_message(msg)

