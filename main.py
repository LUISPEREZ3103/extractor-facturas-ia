import io
import json
import os
import gspread
from google import genai
from google.genai import types
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload

# 1. Cargar variables desde GitHub Secrets
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
DRIVE_FOLDER_ID = os.environ["DRIVE_FOLDER_ID"]
SHEET_ID = os.environ["SHEET_ID"]
CREDS_INFO = json.loads(os.environ["GOOGLE_CREDENTIALS_JSON"])

SCOPES = [
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/spreadsheets",
]

# 2. Autenticar con Google Drive, Sheets y Gemini
creds = service_account.Credentials.from_service_account_info(CREDS_INFO, scopes=SCOPES)
drive_service = build("drive", "v3", credentials=creds)
gc = gspread.authorize(creds)
sheet = gc.open_by_key(SHEET_ID).sheet1
client = genai.Client(api_key=GEMINI_API_KEY)

PROMPT = """
Analiza esta factura o recibo y extrae los datos en formato JSON estricto con estas claves exactas:
{
  "fecha": "YYYY-MM-DD o texto si no es clara",
  "proveedor": "Nombre del comercio o empresa",
  "rif": "RIF, NIT o ID fiscal (o 'N/A')",
  "subtotal": "Monto numérico sin símbolo (o '0')",
  "iva": "Monto numérico del impuesto (o '0')",
  "total": "Monto total numérico sin símbolo",
  "moneda": "USD, VES, EUR, etc."
}
Si algún campo no aparece en el documento, coloca "N/A".
"""


def main():
    # Leer File_IDs ya procesados (Columna I / 9) para evitar duplicados
    processed_ids = set(sheet.col_values(9)[1:])

    query = (
        f"'{DRIVE_FOLDER_ID}' in parents and trashed = false and "
        "(mimeType='image/jpeg' or mimeType='image/png' or mimeType='application/pdf')"
    )
    results = drive_service.files().list(
        q=query, fields="files(id, name, mimeType, webViewLink)"
    ).execute()
    files = results.get("files", [])

    nuevos = 0
    for f in files:
        file_id = f["id"]
        if file_id in processed_ids:
            continue

        print(f"Procesando: {f['name']}...")
        request = drive_service.files().get_media(fileId=file_id)
        fh = io.BytesIO()
        downloader = MediaIoBaseDownload(fh, request)
        done = False
        while not done:
            _, done = downloader.next_chunk()

        response = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=[
                types.Part.from_bytes(data=fh.getvalue(), mime_type=f["mimeType"]),
                PROMPT,
            ],
            config=types.GenerateContentConfig(response_mime_type="application/json"),
        )

        data = json.loads(response.text)
        fila = [
            data.get("fecha", "N/A"),
            data.get("proveedor", "N/A"),
            data.get("rif", "N/A"),
            data.get("subtotal", "0"),
            data.get("iva", "0"),
            data.get("total", "0"),
            data.get("moneda", "N/A"),
            f.get("webViewLink", ""),
            file_id,
        ]
        sheet.append_row(fila)
        nuevos += 1
        print(f"Guardado: {data.get('proveedor')} - {data.get('total')} {data.get('moneda')}")

    print(f"Proceso finalizado. Facturas nuevas registradas: {nuevos}")


if __name__ == "__main__":
    main()
