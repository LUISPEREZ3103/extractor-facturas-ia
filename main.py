def main():
    # Si la hoja está en blanco, crear los encabezados automáticamente (Columnas A a L)
    encabezados = [
        "Fecha", "Proveedor", "RIF", "N° Factura", "N° Control",
        "Monto Exento", "Base Imponible", "IVA", "Total", "Moneda",
        "Enlace Drive", "File_ID",
    ]
    if not sheet.row_values(1):
        sheet.append_row(encabezados, value_input_option="USER_ENTERED")

    # Leer estado actual de Hoja 1 (una sola llamada)
    filas_hoja = sheet.get_all_values()[1:]
    conteo_actual = {}
    claves_existentes = set()

    for fila in filas_hoja:
        if len(fila) >= 4:
            clave = clave_factura(fila[2], fila[3])
            if clave:
                claves_existentes.add(clave)
        if len(fila) >= 12 and fila[11].strip():
            fid = fila[11].strip()
            conteo_actual[fid] = conteo_actual.get(fid, 0) + 1

    hoja_control = obtener_hoja_control()
    control = cargar_control_archivos(hoja_control)
    ignored_files = obtener_archivos_ignorados()

    query = (
        f"'{DRIVE_FOLDER_ID}' in parents and trashed = false and "
        "(mimeType='image/jpeg' or mimeType='image/png' or mimeType='application/pdf')"
    )
    results = drive_service.files().list(
        q=query, fields="files(id, name, mimeType, webViewLink)"
    ).execute()
    files = results.get("files", [])
    mapa_nombres = {f["id"]: f["name"] for f in files}

    # Sincronizar archivos que ya existían en Hoja 1 antes de crear Control_Archivos
    for fid, cant in conteo_actual.items():
        if fid not in control:
            guardar_en_control(hoja_control, control, fid, mapa_nombres.get(fid, "Archivo previo"), cant)

    nuevas_facturas = 0
    restauradas = 0
    duplicados = 0
    alertas_cuadre = 0
    ignorados = 0
    errores = 0

    for f in files:
        file_id = f["id"]
        nombre_archivo = f["name"]

        if nombre_archivo in ignored_files:
            continue

        actuales = conteo_actual.get(file_id, 0)
        modo_restauracion = False

        if file_id in control:
            esperadas = control[file_id]["esperadas"]
            if actuales >= esperadas:
                continue  # Archivo completo (0 llamadas a Gemini)
            modo_restauracion = True
            print(
                f"Detectadas filas faltantes en '{nombre_archivo}' "
                f"({actuales}/{esperadas}). Iniciando restauración..."
            )
        else:
            print(f"Procesando archivo nuevo: {nombre_archivo}...")

        try:
            request = drive_service.files().get_media(fileId=file_id)
            fh = io.BytesIO()
            downloader = MediaIoBaseDownload(fh, request)
            done = False
            while not done:
                _, done = downloader.next_chunk()

            # Reintento automático (hasta 2 intentos) ante fallos temporales de la API
            response = None
            ultimo_error = None
            for intento in range(1, 3):
                try:
                    response = client.models.generate_content(
                        model="gemini-3.5-flash-lite",
                        contents=[
                            types.Part.from_bytes(data=fh.getvalue(), mime_type=f["mimeType"]),
                            PROMPT,
                        ],
                        config=types.GenerateContentConfig(response_mime_type="application/json"),
                    )
                    break
                except Exception as err_api:
                    ultimo_error = err_api
                    print(f"  [AVISO] Intento {intento} fallido en {nombre_archivo}: {err_api}")
                    if intento < 2:
                        time.sleep(6)

            if response is None:
                raise RuntimeError(f"Error de conexión o cuota con IA tras reintentos: {ultimo_error}")

            facturas = json.loads(response.text)
            if isinstance(facturas, dict):
                facturas = [facturas]

            facturas_validas = [d for d in facturas if isinstance(d, dict) and es_factura_valida(d)]

            if not facturas_validas:
                ignorados += 1
                msg = "El archivo no corresponde a una factura o recibo válido (sin montos ni datos fiscales)."
                print(f"  [IGNORADO] {nombre_archivo}: {msg}")
                registrar_aviso(nombre_archivo, "IGNORADO", msg)
                continue

            guardadas_archivo = 0

            for data in facturas_validas:
                clave = clave_factura(data.get("rif", ""), data.get("numero_factura", ""))
                if clave and clave in claves_existentes:
                    if modo_restauracion:
                        # Esta factura seguía intacta en Hoja 1; la omitimos sin duplicar
                        continue
                    duplicados += 1
                    msg_dup = (
                        f"Factura duplicada bloqueada: {data.get('proveedor', 'N/A')} "
                        f"(RIF {data.get('rif', 'N/A')} | Fact. {data.get('numero_factura', 'N/A')}) "
                        f"ya existe en Hoja 1."
                    )
                    print(f"  [DUPLICADO] {msg_dup}")
                    registrar_aviso(nombre_archivo, "DUPLICADO", msg_dup)
                    continue

                fila = [
                    data.get("fecha", "N/A"),
                    data.get("proveedor", "N/A"),
                    data.get("rif", "N/A"),
                    data.get("numero_factura", "N/A"),
                    data.get("numero_control", "N/A"),
                    data.get("monto_exento", "0.00"),
                    data.get("base_imponible", "0.00"),
                    data.get("iva", "0.00"),
                    data.get("total", "0.00"),
                    data.get("moneda", "N/A"),
                    f'=HYPERLINK("{f.get("webViewLink", "")}", "{nombre_archivo.replace(chr(34), "")}")',
                    file_id,
                ]
                sheet.append_row(fila, value_input_option="USER_ENTERED")
                guardadas_archivo += 1
                if clave:
                    claves_existentes.add(clave)

                if modo_restauracion:
                    restauradas += 1
                    print(f"  -> Restaurada: {data.get('proveedor')} | Factura: {data.get('numero_factura')}")
                else:
                    nuevas_facturas += 1
                    print(f"  -> Guardada: {data.get('proveedor')} | Factura: {data.get('numero_factura')} | Total: {data.get('total')} {data.get('moneda')}")

                alerta = validar_cuadre_contable(data)
                if alerta:
                    alertas_cuadre += 1
                    print(f"  [REVISAR] {alerta}")
                    registrar_aviso(nombre_archivo, "REVISAR", alerta)

            # Actualizar conteo esperado en Control_Archivos
            total_final_archivo = actuales + guardadas_archivo
            guardar_en_control(hoja_control, control, file_id, nombre_archivo, total_final_archivo)

            if modo_restauracion and guardadas_archivo > 0:
                registrar_aviso(
                    nombre_archivo,
                    "RESTAURADO",
                    f"Se detectaron filas eliminadas en Hoja 1 y se restauró automáticamente {guardadas_archivo} factura(s) faltante(s).",
                )

            time.sleep(5)

        except json.JSONDecodeError:
            errores += 1
            msg = "El archivo está borroso o no tiene estructura legible de factura."
            print(f"  [ERROR] {nombre_archivo}: {msg}")
            registrar_aviso(nombre_archivo, "ERROR", msg)
            continue
        except Exception as e:
            errores += 1
            print(f"  [ERROR] {nombre_archivo}: {e}")
            registrar_aviso(nombre_archivo, "ERROR", str(e))
            continue

    print(
        f"Proceso finalizado. Nuevas: {nuevas_facturas} | Restauradas: {restauradas} | "
        f"Duplicados bloqueados: {duplicados} | Alertas contables: {alertas_cuadre} | "
        f"Ignorados: {ignorados} | Errores: {errores}"
    )


if __name__ == "__main__":
    main()
