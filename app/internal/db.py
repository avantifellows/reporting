import boto3
from dotenv import load_dotenv
import os
from pymongo import MongoClient
import json
from google.oauth2 import service_account
from google.cloud import bigquery

# when running app locally -- use load_dotenv
# when running app via gh actions -- variables already exist via secrets
# so no need to load_dotenv
if not all(
    key in os.environ
    for key in [
        "DYNAMODB_URL",
        "DYNAMODB_REGION",
        "MONGO_AUTH_CREDENTIALS",
        "BQ_CREDENTIALS_SECRET_NAME",
    ]
):
    # Update and use `.env.prod` to access the prod dynamodb table
    # or use `.env.staging` to access the staging dynamodb table
    # TODO: Staging table doesn't exist as of now :p - so maybe we should create it in the future
    load_dotenv("../.env.local")


def initialize_reports_db():
    # On Lambda, DynamoDB access comes from the function's own IAM role (see
    # templates/*.yaml). An explicit key pair is only used when both values are
    # set, e.g. for local runs from .env.local.
    access_key = os.getenv("DYNAMODB_ACCESS_KEY")
    secret_key = os.getenv("DYNAMODB_SECRET_KEY")
    credentials = {}
    if access_key and secret_key:
        credentials = {
            "aws_access_key_id": access_key,
            "aws_secret_access_key": secret_key,
        }

    ddb = boto3.resource(
        "dynamodb",
        endpoint_url=os.getenv("DYNAMODB_URL"),
        region_name=os.getenv("DYNAMODB_REGION"),
        **credentials,
    )

    return ddb


def initialize_quiz_db():
    quiz_db = MongoClient(os.getenv("MONGO_AUTH_CREDENTIALS"))
    return quiz_db


def initialize_bigquery():
    secret_name = os.environ.get("BQ_CREDENTIALS_SECRET_NAME")
    client = boto3.client(
        "secretsmanager"
    )  # no need for credentials - lambda will provide
    secret_value = client.get_secret_value(SecretId=secret_name)
    credentials_json = json.loads(secret_value["SecretString"])
    credentials = service_account.Credentials.from_service_account_info(
        credentials_json
    )

    bigquery_details = {
        "project": "avantifellows",
        "region": "asia-south1",
    }

    return bigquery.Client(
        project=bigquery_details["project"],
        location=bigquery_details["region"],
        credentials=credentials,
    )
