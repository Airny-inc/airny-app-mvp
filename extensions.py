from authlib.integrations.flask_client import OAuth
from flask_login import LoginManager
from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy

from core.events import EventBus
from core.registry import ExtensionRegistry
from utils.mail import SendMail

db = SQLAlchemy()
migrate = Migrate()
login_manager = LoginManager()
oauth = OAuth()

extension_registry = ExtensionRegistry()
event_bus = EventBus()
mail = SendMail()
