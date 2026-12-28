# Prueba de Daikin Madoka On-Demand en Home Assistant OS

Versión preliminar [v3.16.3b1](https://github.com/OMendozaG/daikin_madoka_ondemand/releases/tag/v3.16.3b1).
La radio se ha simulado en las pruebas automáticas. Esta guía permite comprobar
el comportamiento físico del BRC1H y volver a la versión anterior.

## Actualizar una instalación operativa

1. Crea una copia de seguridad completa en **Ajustes → Sistema → Copias de seguridad**.
   Anota la versión de Home Assistant, la versión original de Madoka, el adaptador,
   los identificadores de las entidades y los ajustes de climatización.
   Pausa las automatizaciones que envían órdenes y las actualizaciones automáticas
   de este paquete. Cierra Madoka Assistant.
2. Mantén el adaptador que ya funciona. En VirtualBox comprueba que la VM
   tiene asignado el dispositivo USB. Comprueba en Home Assistant que Bluetooth
   lo detecta. No borres la entrada de Daikin Madoka, sus entidades ni los vínculos.
3. Descarga [daikin_madoka.zip](https://github.com/OMendozaG/daikin_madoka_ondemand/releases/download/v3.16.3b1/daikin_madoka.zip).
   Con acceso a la carpeta de configuración, guarda la carpeta original
   `custom_components/daikin_madoka` fuera de `custom_components`. Extrae el ZIP
   en una carpeta nueva con el mismo nombre. Desde el complemento Terminal & SSH
   la ruta habitual es `/config`. El SSH del host puede mostrar otra ruta.
   Identifica la carpeta por `configuration.yaml` antes de cambiar nada.
4. Comprueba que `/config/custom_components/daikin_madoka/manifest.json` contiene
   `"version": "3.16.3b1"` y que `session.py` está a su lado. Evita anidar
   dos carpetas `daikin_madoka`. Reinicia Home Assistant.
5. En **Ajustes → Dispositivos y servicios → Daikin Madoka → Configurar**
   verifica primero **Conexión permanente**. Después elige **Conexión bajo
   demanda**, introduce **300 segundos** y guarda. La entrada se recarga sola.
   Si el intervalo previo era inferior a 60 segundos, súbelo al cambiar de modo.

**Reversión**. Vuelve a conexión permanente, guarda y sustituye la carpeta
de prueba por la original. Reinicia Home Assistant y comprueba las entidades
antes de reactivar automatizaciones y actualizaciones. Si algo no coincide,
restaura la copia completa. Una actualización de la integración original por
Marketplace o HACS puede sobrescribir los archivos manuales.

## Repositorio personalizado en una instalación nueva

El paquete usa el dominio original. Si Marketplace ya gestiona ese dominio,
utiliza el procedimiento anterior. Evita desinstalar o volver a emparejar
para probar esta versión.

- Desde Core 2026.11, abre **Ajustes → Marketplace → Añadir desde enlace**.
  Conecta GitHub si lo pide, introduce
  `https://github.com/OMendozaG/daikin_madoka_ondemand` y añade el repositorio.
  Ábrelo y selecciona **⋮ → Instalar otra versión → v3.16.3b1**.
  Si solo aparece `main`, esa rama instala la carpeta de la integración
  y puede cambiar entre versiones. Para probar exactamente la beta, usa el ZIP
  anterior. Un error 404 en `releases/download/main/daikin_madoka.zip`
  indica que el gestor aún usa los metadatos anteriores del repositorio.
- Con HACS anterior, abre **HACS → ⋮ → Repositorios personalizados**,
  introduce esa URL, selecciona **Integración** y añade el repositorio.
  Busca el fork, muestra las versiones preliminares y descarga la beta.
  Si el gestor no ofrece una versión preliminar, usa el ZIP.
- Reinicia Home Assistant y añade **Daikin Madoka** una sola vez. La
  configuración inicial de un mando nuevo puede necesitar confirmar un
  código físico. Sigue los [requisitos del proyecto](../README.md#requirements).

## Protocolo manual

| Prueba | Qué comprobar |
| --- | --- |
| Referencia | Conexión permanente, mismos identificadores, lecturas y órdenes que con la versión original. |
| Primera consulta | Al guardar bajo demanda observa el sensor de estado. Tras conectar y leer debe indicar «En espera (desconectado)». La climatización sigue disponible y el problema de datos desactualizados está apagado. |
| Móvil | Abre Madoka Assistant y cambia una consigna. Mantén el móvil conectado durante una consulta. Comprueba que el dato anterior se conserva, aparece el aviso desde el primer fallo y aumenta el contador. No pulses Reconectar. |
| Orden con el móvil conectado | Intenta una sola orden inocua y comprueba el error en HA si el móvil retiene el enlace. Comprueba en el mando qué ocurrió. No se debe mostrar una consigna sin confirmar ni repetir una orden fallida. |
| Recuperación | Cierra completamente la aplicación. Espera al siguiente sondeo, que puede demorarse hasta 15 minutos si se activó la protección. Comprueba la lectura física, la fecha, el contador a cero y el retorno a espera. |
| Escrituras | Comprueba encendido, apagado, modo, ventilador, temperatura y, si está habilitado AUTO de doble consigna, ambos límites. Respeta las restricciones del equipo. Comprueba el brillo si lo usas. El reinicio de filtro solo procede tras mantenimiento real. |
| Concurrencia | Ejecuta una acción al comenzar un sondeo y dos acciones próximas desde un script. Anota tiempos y posibles errores. Deben ejecutarse en serie o caducar. La app debe poder volver a conectar. |
| Recarga y reinicio | Recarga durante una lectura. Reinicia con el móvil conectado. Sin una consulta válida, la climatización queda no disponible. Cierra la app y verifica recuperación sin duplicados. |
| Cambio de adaptador | Repite el protocolo por separado con UB500, BT0067 y, si existe, proxy ESPHome. Un adaptador distinto puede requerir emparejamiento propio. No des por transferidas las claves del anterior. |

En **Herramientas para desarrolladores → Estados** comprueba los atributos
del sensor de conexión. `last_poll` describe el último sondeo.
`last_successful_poll` muestra su última fecha válida en UTC.
`consecutive_failed_polls` cuenta fallos seguidos. `last_error` identifica la
fase del último fallo. `data_stale` también está en la entidad de climatización.
El estado `busy_or_unreachable` puede indicar ausencia de señal o de una
ruta con vínculo conocido. Bluetooth no identifica con certeza al móvil.

Una orden puede fallar en la verificación después de modificar el equipo.
Consulta el mando antes de repetirla. Si aparecen códigos de emparejamiento
inesperados, interrumpe las pruebas y verifica las claves del adaptador o proxy.
El botón Reconectar abre deliberadamente una ventana de emparejamiento.
No lo uses como botón de actualización automática.

## Prueba desde un script antes de usar Xiaomi Miot

En el editor YAML de una acción de Home Assistant, cambia el identificador de
ejemplo por el existente y elige una consigna válida para el modo actual.

```yaml
action: climate.set_temperature
target:
  entity_id: climate.salon
data:
  temperature: 22
```

Con el móvil desconectado, debe ejecutarse sin esperar 300 segundos al
siguiente sondeo. Confirma la consigna en el mando y la vuelta a espera.
Para una futura automatización comprueba que el termómetro Xiaomi tiene un
valor reciente, que la entidad de climatización está disponible y que
`data_stale` es falso. Usa histéresis y evita enviar repetidamente la misma
consigna. Deja las automatizaciones pausadas hasta terminar el protocolo.

Anota para cada prueba la versión, adaptador o proxy, duración, estado del
sensor, lectura física, resultado y hora. Si compartes registros, elimina
direcciones Bluetooth, identificadores privados y códigos. Informa de los
problemas en [las incidencias del fork](https://github.com/OMendozaG/daikin_madoka_ondemand/issues).
