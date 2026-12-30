# Prueba de home-asistant-daikin_madoka en Home Assistant OS

Versión preliminar [v3.16.3b4](https://github.com/OMendozaG/home-asistant-daikin_madoka/releases/tag/v3.16.3b4).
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
3. Descarga [daikin_madoka.zip](https://github.com/OMendozaG/home-asistant-daikin_madoka/releases/download/v3.16.3b4/daikin_madoka.zip).
   Con acceso a la carpeta de configuración, guarda la carpeta original
   `custom_components/daikin_madoka` fuera de `custom_components`. Extrae el ZIP
   en una carpeta nueva con el mismo nombre. Desde el complemento Terminal & SSH
   la ruta habitual es `/config`. El SSH del host puede mostrar otra ruta.
   Identifica la carpeta por `configuration.yaml` antes de cambiar nada.
4. Comprueba que `/config/custom_components/daikin_madoka/manifest.json` contiene
   `"version": "3.16.3b4"` y que `session.py` está a su lado. Evita anidar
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
  `https://github.com/OMendozaG/home-asistant-daikin_madoka` y añade el repositorio.
  Ábrelo y selecciona **⋮ → Instalar otra versión → v3.16.3b4**.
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

## Opciones y pruebas de la beta 4

Si el fork ya está instalado desde Marketplace, actualízalo desde su ficha,
reinicia Home Assistant y recarga el navegador para cargar la tarjeta nueva.
Se conservan los ajustes guardados. Sin ajustes previos se usa **Conexión bajo
demanda** cada **300 segundos**. Verifica los valores en **Configurar**.

Para comprobar los tiempos en los pasos siguientes, activa **Estado de
conexión detallado** en **Configurar**. Puedes desactivarlo al terminar.

1. Deja activo **Conectar para aplicar cambios**. Apagado, las órdenes solo
   funcionan si hay una conexión abierta. No se guardan para un sondeo futuro.
2. **Autodesconexión después de cambios** admite 0–120 segundos. Con 15 s,
   cambia dos veces la consigna con 10 s de separación. Comprueba que se usa
   una conexión y se libera 15 s después de verificar el último cambio. Cero
   desconecta al terminar el trabajo pendiente. Un sondeo ordinario por sí
   solo no retiene el enlace.
3. Deja activo **Sondear tras los cambios y reiniciar el intervalo**. Al enviar
   una orden a mitad del intervalo, la última consulta debe avanzar tras la
   verificación y el siguiente sondeo debe llegar unos 300 s después.
   Desactívalo y repite. Se leen solo los registros modificados y se mantiene
   el plazo inicial. La lectura del consumo sigue siendo opcional. Se hace
   dentro del sondeo completo cuando corresponde, con al menos cinco minutos
   entre lecturas de hoy y una lectura diaria de los demás períodos.
4. **Sincronizar al abrir el panel del Madoka** viene activo. Con la app cerrada
   y Bluetooth en espera, abre el dial o el detalle de una fila. Comprueba la
   hora del sondeo. Pasados 15 s, repite desde el diálogo estándar de clima.
   Solo se solicita el mando elegido. El diálogo estándar depende de que el
   navegador haya cargado el recurso de la tarjeta y emita `hass-more-info`.
   Las vistas externas o los enlaces directos pueden omitirlo. Se agrupan
   aperturas del mismo mando en 15 s. Desactiva la opción si quieres mirar el
   panel sin ocupar el Bluetooth. También puedes desactivarla por tarjeta.
5. Con el equipo apagado, selecciona calefacción y cambia la consigna mientras
   conecta. La tarjeta debe indicar **Pendiente**. En HA comprueba
   `command_pending` y `assumed_state`. Si falla se recupera la última lectura
   confirmada. Las automatizaciones deben esperar a que `command_pending` y
   `data_stale` estén desactivados antes de actuar sobre valores confirmados.

## Estado de conexión detallado

Viene desactivado, también al actualizar. Con la conexión bajo demanda, un
sondeo correcto sin incidencias no genera eventos del sensor de conexión.
Al enviar una orden o pulsar **Reconectar**, consulta el resultado final en
`last_action_result` y la hora en `last_action_at`. El sensor indica
«En espera» aunque el enlace siga abierto unos segundos para otra orden.
Los fallos y la recuperación siguen visibles. El climatizador y el sensor
**Manejado manualmente** se actualizan con normalidad.

Actívalo para ver «Conectando», «Conectado» y «En espera» durante sondeos y
acciones. También recupera los atributos `last_successful_poll`,
`consecutive_failed_polls` y `last_error` en ambos modos de conexión.
Si tienes automatizaciones que los consultan, activa esta opción al actualizar.
El cambio se aplica sin reiniciar Home Assistant.

## Manejado manualmente

En la ficha del dispositivo, el sensor **Manejado manualmente** muestra la
fecha y hora del último cambio externo detectado. También puedes consultarlo
en **Herramientas para desarrolladores → Plantillas**. Sustituye el identificador
del ejemplo por el de tu climatizador.

```jinja
{{ state_attr('climate.madoka', 'last_manual_change') }}
```

1. La primera lectura fija la referencia. Hasta detectar un cambio externo,
   el sensor indica «Desconocido» y el atributo vale `None`.
2. Desde Home Assistant cambia la consigna, el modo, la velocidad del ventilador
   o el encendido. Comprueba que se guardan los valores confirmados y se mantiene
   la hora anterior. Si la verificación es parcial, solo se actualizan los
   registros leídos.
3. Cambia uno de esos ajustes en el mando o en Madoka Assistant. Cierra la app
   para liberar el Bluetooth. El siguiente sondeo correcto actualizará el
   climatizador y la hora. Repite el sondeo sin tocar nada y comprueba que la
   hora se conserva. Devuelve el ajuste al valor anterior desde el mando y
   comprueba que la hora avanza de nuevo.
4. Recarga la integración y comprueba que se recupera la fecha del sensor.
   La primera lectura tras la recarga vuelve a fijar la referencia.

La hora corresponde a la detección. Con el intervalo predeterminado de 300 s
puede haber varios minutos de diferencia. El mando, la aplicación y una
programación del equipo pueden producir el mismo resultado. Si el ajuste
vuelve a su valor anterior entre dos lecturas, el cambio pasa inadvertido.

## Protocolo manual

| Prueba | Qué comprobar |
| --- | --- |
| Referencia | Conexión permanente, mismos identificadores, lecturas y órdenes que con la versión original. |
| Primera consulta | Al guardar bajo demanda observa el sensor de estado. Tras conectar y leer debe indicar «En espera». La climatización sigue disponible y el problema de datos desactualizados está apagado. |
| Móvil | Abre Madoka Assistant y cambia una consigna. Mantén el móvil conectado durante una consulta. Comprueba que el dato anterior se conserva, aparece el aviso desde el primer fallo y aumenta el contador. No pulses Reconectar. |
| Orden con el móvil conectado | Intenta una sola orden inocua y comprueba el error en HA si el móvil retiene el enlace. Comprueba en el mando qué ocurrió. Una consigna provisional debe desaparecer al fallar. La orden no debe repetirse. |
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
tanto `data_stale` como `command_pending` son falsos. Usa histéresis y evita enviar repetidamente la misma
consigna. Deja las automatizaciones pausadas hasta terminar el protocolo.

Anota para cada prueba la versión, adaptador o proxy, duración, estado del
sensor, lectura física, resultado y hora. Si compartes registros, elimina
direcciones Bluetooth, identificadores privados y códigos. Informa de los
problemas en [las incidencias del fork](https://github.com/OMendozaG/home-asistant-daikin_madoka/issues).
