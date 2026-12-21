"""Run with python -m app.manage create-admin or python -m app.manage seed."""
import argparse
from getpass import getpass

from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import User, engine
from app.schemas import Register
from app.security import hasher
from app.seed import seed


def create_admin(db, details: Register):
    admin = User(name=details.name, mobile=details.mobile,
                 email=details.email.lower() if details.email else None,
                 password_hash=hasher.hash(details.password.get_secret_value()), role="admin")
    db.add(admin)
    db.flush()
    return admin


def main():
    parser = argparse.ArgumentParser(description="Manage the BHIT API database")
    parser.add_argument("command", choices=["create-admin", "seed"])
    args = parser.parse_args()
    try:
        with Session(engine) as db, db.begin():
            if args.command == "seed":
                count = seed(db)
                message = f"Inserted {count} catalog records"
            else:
                details = Register(name=input("Name: "), mobile=input("Mobile: "),
                                   email=input("Email (optional): ").strip() or None,
                                   password=getpass("Password: "),
                                   confirm_password=getpass("Confirm password: "))
                admin = create_admin(db, details)
                message = f"Created admin {admin.id}"
    except ValidationError as exc:
        raise SystemExit(exc.errors(include_input=False)[0]["msg"]) from None
    except IntegrityError:
        raise SystemExit("Conflicting data. No changes committed. Check unique fields.") from None
    print(message)


if __name__ == "__main__":
    main()
