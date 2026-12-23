# Officer accounts for the website (synthetic)

`officers.json` holds the officers who can sign in to the website. Each password is stored only as a salted
PBKDF2-SHA256 hash (`web/auth.py`); the name in every log line comes from the sign-in.

Demo accounts, for the hackathon demo and the tests only. It is synthetic, like every case here:

| Officer ID | Password | Signs in as |
|---|---|---|
| `UK-DDN-CC-0417` | `trail-demo-2026` | Inspector Synthetic IO, Cyber Crime Police Station (synthetic), Dehradun |
| `UK-DDN-CC-0418` | `trail-demo-2026` | Sub-Inspector Synthetic Two, Cyber Crime Police Station (synthetic), Dehradun |

The sign-in page lists both: picking one fills its ID and password. Sign out to switch officers.

Add or replace an officer (asks for the password twice), from `code/`:

    python -m web.auth add --id UK-DDN-CC-0418 --name "Sub-Inspector A" --station "Cyber Crime PS, Dehradun"

A real deployment would use the station's own accounts and never a password written in a file like this one.
