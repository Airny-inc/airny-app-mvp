# Airny - Flask Application

Modern Flask web application with integrated email/password authentication and Google OAuth ("Sign in with Gmail").

## Features

- **Email & Password Authentication**: Secure registration and login powered by Werkzeug security password hashing and Flask-WTF.
- **Sign In with Google (Gmail)**: Seamless OAuth 2.0 OpenID Connect integration via Authlib.
- **Account Linking**: Users who register via email can also sign in via Google with the same email, automatically linking their accounts.
- **Session Management**: Powered by Flask-Login with remember-me support, user profiles, and protected routes.
- **Modern UI**: Styled with Tailwind CSS and Alpine.js, responsive layouts, and flash notification feedback.
- **SQLite / PostgreSQL Ready**: Preconfigured with SQLAlchemy and Flask-Migrate.

---

## Getting Started

### 1. Installation

Using `uv` (recommended):
```bash
uv sync
```

Or using standard `pip`:
```bash
python -m venv .venv
source .venv/bin/activate
pip install -r pyproject.toml
```

### 2. Environment Setup

Copy `.env.example` to `.env`:
```bash
cp .env.example .env
```

Edit `.env` to configure your settings:
```env
SECRET_KEY=your-random-secret-key
DATABASE_URL=sqlite:///airny.db
GOOGLE_CLIENT_ID=your-google-client-id.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=your-google-client-secret
```

#### Setting up Google OAuth (Gmail Login):
1. Go to the [Google Cloud Console](https://console.cloud.google.com/).
2. Create or select a project.
3. Under **APIs & Services** > **OAuth consent screen**, set up the consent screen (User Type: External).
4. Under **APIs & Services** > **Credentials**, click **Create Credentials** > **OAuth Client ID**.
5. Select **Web application** and add the following to **Authorized redirect URIs**:
   - `http://localhost:5000/auth/google/callback`
   - `http://127.0.0.1:5000/auth/google/callback`
6. Copy the **Client ID** and **Client Secret** into your `.env` file.

> **Note:** If Google OAuth credentials are not provided in `.env`, the application will still allow email/password authentication and gracefully notify users to configure Google credentials if they click "Continue with Google".

---

### 3. Running the Application

Start the development server:
```bash
uv run python app.py
```
Or with Gunicorn:
```bash
uv run gunicorn app:app
```

Open [http://127.0.0.1:5000](http://127.0.0.1:5000) in your browser.

---

### 4. Running Tests

Run the automated test suite:
```bash
uv run python -m unittest discover -s tests -p "test_*.py" -v
```

---

## Authentication Routes

| Endpoint | Method | Description |
|---|---|---|
| `/auth/login` | GET, POST | Email & Password login, Google OAuth entry |
| `/auth/register` | GET, POST | Create new account with email & password |
| `/auth/logout` | POST | Sign out current user |
| `/auth/google` | GET | Redirects user to Google OAuth consent |
| `/auth/google/callback` | GET | Handles Google OAuth callback and session creation |
| `/profile` | GET | Protected user profile dashboard |
