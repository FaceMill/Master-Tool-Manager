import os

COMPANY_NAME = "MTM"
ADDIN_NAME = os.path.basename(os.path.dirname(__file__))
PREFIX = "MTM_"
DEBUG = os.path.exists(os.path.join(os.path.dirname(__file__), ".debug"))
