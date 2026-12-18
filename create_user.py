import getpass

from db import QuizDatabaseError, create_user


def main() -> int:
    username = input("Username: ").strip()
    gmail = input("Gmail address: ").strip()
    password = getpass.getpass("Password: ")
    confirmation = getpass.getpass("Confirm password: ")

    if password != confirmation:
        print("Passwords do not match.")
        return 1

    try:
        create_user(username, password, gmail=gmail)
    except ValueError as error:
        print(error)
        return 1
    except QuizDatabaseError:
        print("Could not create the user account.")
        return 1

    print("User account created.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
