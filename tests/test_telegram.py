from unittest.mock import AsyncMock

import pytest

from adnani.database import Database
from adnani.services.scanner import MarketScanner
from adnani.services.telegram import TelegramControlPlane


# Telegram control-plane tests
