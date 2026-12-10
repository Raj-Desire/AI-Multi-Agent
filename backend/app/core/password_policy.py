"""One password rule for every place a person sets a password (new organization, new admin, new user, resets).

At least 8 characters, at least one capital letter and one special symbol, no spaces, at most 72 bytes
(bcrypt ignores anything longer, so longer values would silently weaken), and not an obviously guessable value.
Login is deliberately NOT checked, so accounts created before this rule can still sign in.
"""

MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_BYTES = 72
PASSWORD_RULE_TEXT = "Password must be at least 8 characters and include one capital letter and one special symbol, with no spaces."

# Mirrored in frontend/src/utils/password.ts. Compared after lower-casing and removing spaces.
_COMMON = {
    "password", "password1", "password12", "password123", "password1234", "passw0rd123", "1234567890", "12345678910",
    "0123456789", "qwertyuiop", "qwerty12345", "qwerty123456", "1q2w3e4r5t", "iloveyou123", "welcome123", "welcome1234",
    "admin12345", "administrator", "letmein1234", "changeme123", "abcdefghij", "abcd123456", "aaaaaaaaaa", "0000000000",
}


def password_problem(password: str) -> str | None:
    """Returns what is wrong with the password, or None when it is acceptable."""
    value = password or ""
    if len(value) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
    if any(ch.isspace() for ch in value):
        return "Password must not contain spaces."
    if not any(ch.isupper() for ch in value):
        return "Password must include at least one capital letter."
    if not any(not ch.isalnum() for ch in value):
        return "Password must include at least one special symbol (for example ! @ # $ %)."
    if len(value.encode("utf-8")) > MAX_PASSWORD_BYTES:
        return "Password is too long (72 bytes maximum)."
    compact = value.lower().replace(" ", "")
    if compact in _COMMON or len(set(compact)) <= 2:
        return "Password is too easy to guess. Choose a longer or less common one."
    return None


def validate_password(value: str) -> str:
    """Pydantic validator body: returns the password unchanged or raises ValueError with a clear message."""
    problem = password_problem(value)
    if problem:
        raise ValueError(problem)
    return value
