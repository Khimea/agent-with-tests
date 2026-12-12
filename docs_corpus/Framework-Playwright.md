# Framework-Playwright

Framework de automatización web en JavaScript (CommonJS) con **Playwright**, **Cucumber** (Gherkin) y **Allure**. Los tests de ejemplo corren contra [Demoblaze](https://www.demoblaze.com).

## Qué incluye

- Playwright para manejar el navegador (Chromium, Firefox, WebKit y emulación mobile).
- Escenarios en Gherkin con Cucumber.
- Patrón **LAT** (Locators, Actions, Tasks), organizado por página.
- Reporte Allure con captura del paso fallido, screenshots, video y traza.
- Alias de módulos y `jsconfig.json` para el autocompletado del editor.
- ESLint y Prettier.
- Workflows de GitHub Actions: push, ejecución manual, todos los navegadores y mobile.

## Requisitos

| Qué | Detalle |
|---|---|
| Node.js | 20 o superior (CI usa 24) |
| Navegadores de Playwright | `npx playwright install` |
| Java | Solo para generar el reporte Allure |

## Instalación

```bash
git clone https://github.com/Khimea/Framework-Playwright.git
cd Framework-Playwright
npm install
npx playwright install
cp .env.example .env     # en PowerShell: Copy-Item .env.example .env
```

Completá `.env` con la URL del sistema bajo prueba (`WEB_URL`). Para Demoblaze: `https://www.demoblaze.com`.

## Patrón LAT: Locators, Actions, Tasks

El código se organiza **por página**, no por flujo. Todos los archivos de una página comparten nombre (`home.*`, `product.*`, `cart.*`) y se reparten en tres capas, más los steps que las conectan al Gherkin.

```
Feature (Gherkin)  ->  Steps  ->  Task  ->  Actions  ->  Locators  ->  Página
   qué se prueba       pegamento  orquesta   interactúa   dónde está
                                  y valida   con la UI    cada elemento
```

| Capa | Archivo | Responsabilidad | Reglas |
|---|---|---|---|
| **L**ocators | `src/locators/<pagina>.locators.js` | Dice **dónde** está cada elemento. | Solo selectores. Cada locator es una función `() => getPage().getByRole(...)`. Sin lógica de negocio. |
| **A**ctions | `src/actions/<pagina>.actions.js` | Dice **cómo** se interactúa con la UI (click, fill, navegar). | Usa locators. **Sin `expect`**. Un método, una interacción. |
| **T**asks | `src/tasks/<pagina>.task.js` | Combina actions en flujos y **valida** el resultado. | Extiende la clase de actions de la misma página. Acá viven los `expect`. Se exporta como instancia. |
| Steps | `src/steps/<pagina>.Steps.js` | Conecta el texto Gherkin con un task. | Sin selectores ni lógica; solo llama al task. |

Ejemplo mínimo (login):

```js
// src/locators/login.locators.js
require('module-alias/register');
const { getPage } = require('@session');
const locators = {
    usernameInput: () => getPage().getByLabel('Usuario'),
    loginButton: () => getPage().getByRole('button', { name: 'Login' }),
    welcome: () => getPage().getByRole('heading', { name: 'Bienvenido' }),
};
module.exports = { locators };

// src/actions/login.actions.js
require('module-alias/register');
const { getPage } = require('@session');
const elements = require('@locators/login.locators').locators;
class actions {
    async typeUsername(value) { await elements.usernameInput().fill(value); }
    async clickLogin() { await elements.loginButton().click(); }
}
module.exports = { actions };

// src/tasks/login.task.js
require('module-alias/register');
const { expect } = require('@playwright/test');
const { actions } = require('@actions/login.actions');
const elements = require('@locators/login.locators').locators;
class LoginTask extends actions {
    async loginAs(user) { await this.typeUsername(user); await this.clickLogin(); }
    async validateLogin() { await expect(elements.welcome()).toBeVisible(); }
}
module.exports = new LoginTask();

// src/steps/login.Steps.js
require('module-alias/register');
const { When, Then } = require('@cucumber/cucumber');
const login = require('@tasks/login.task');
When(/^Ingresar como (.*)$/, async (user) => login.loginAs(user));
Then('Validar acceso exitoso', async () => login.validateLogin());
```

**Por qué esta separación:**

- Si cambia un selector, se toca **un solo lugar** (el locator).
- Si cambia cómo se hace una interacción, se toca la action y todos los flujos la heredan.
- Si cambia el flujo de negocio, se toca el task; los selectores no se enteran.
- Las aserciones están todas en los tasks, así que un fallo siempre tiene el mismo origen.

### Por qué los locators son funciones y no texto

Cada locator se escribe como una función flecha:

```js
product: (name) => getPage().getByRole('link', { name, exact: true }),
```

y no como un texto (`product: 'Samsung galaxy s7'`) ni como una variable ya resuelta (`product = getPage().getByRole('link', ...)`). El motivo:

- **La página no existe cuando se carga el archivo.** El hook `Before` crea una página nueva por escenario. Un locator resuelto al importar el módulo fallaría o quedaría atado a la página de un escenario anterior.
- **La función se evalúa al usarla**, con la página activa en ese momento. Si una acción abre un popup y el hook cambia la página de la sesión, el locator siguiente ya apunta a la página correcta.
- **Permite locators con parámetros**, por ejemplo `row: (name) => getPage().getByRole('row', { name })`.
- **Permite usar `getByRole`, `getByText`, `filter`**, que no se pueden guardar como un simple texto.

Con un texto también se podría trabajar, pero habría que escribir `getPage().getByRole(...)` en cada uso y se perderían las dos últimas ventajas.


### Cómo escribir locators

Se busca el elemento **como lo percibe el usuario**, no por cómo está construido el HTML. Orden de preferencia:

| # | Locator | Cuándo | Ejemplo |
|---|---|---|---|
| 1 | `getByRole(rol, { name })` | Botones, links, campos, títulos, diálogos, tablas. Es la primera opción. | `getByRole('button', { name: 'Purchase' })` |
| 2 | `getByLabel(texto)` | Campos de formulario con `<label>`. | `getByLabel('Usuario')` |
| 3 | `getByPlaceholder(texto)` | Campos sin label pero con placeholder. | `getByPlaceholder('Buscar')` |
| 4 | `getByText(texto)` | Texto que no tiene rol (mensajes, párrafos). | `getByText('Sin resultados')` |
| 5 | `getByTestId(id)` | Cuando el equipo de desarrollo agrega `data-testid`. Es el más estable si no hay nombre accesible. | `getByTestId('cart-total')` |
| 6 | `locator(css)` | **Último recurso**, cuando nada de lo anterior sirve. Preferí un `#id` estable y evitá clases de estilo o posiciones. | `locator('#cartur')` |

Reglas prácticas:

- **Acotar con un contenedor** cuando un nombre se repite: `getByRole('navigation').getByRole('link', { name: 'Cart' })` distingue el link de la barra del botón "Add to cart". Lo mismo con `getByRole('dialog', { name: '...' })` para un formulario modal.
- **`exact: true`** cuando un nombre es parte de otro (`'Samsung galaxy s7'` no debe coincidir con otro producto que lo contenga).
- **Parametrizar** los elementos que se repiten (un producto, una fila, un link del menú) en vez de un locator por cada uno.
- **No usar clases de estilo** (`.card-title`, `.btn-primary`) ni cadenas largas de CSS (`#tbodyid > div.row > div > a`): se rompen con cualquier rediseño. Una vez, además, `.card-title` apuntaba al `<h4>` que ocupa todo el ancho de la tarjeta y el click caía fuera del link en mobile.
- Para descubrir el nombre accesible de un elemento: `await locator.ariaSnapshot()` o el Inspector (`npx playwright codegen <url>`).

**Para agregar una página nueva:** creá los cuatro archivos con el mismo nombre (`<pagina>.locators.js`, `.actions.js`, `.task.js`, `.Steps.js`) y `features/<pagina>.feature`. `cucumber.json` los carga solos por glob, sin registrar nada.

## Páginas del proyecto

El ejemplo está segmentado por las páginas de Demoblaze. Cada una tiene sus cuatro archivos (`locators`, `actions`, `task`, `Steps`):

| Página | Qué cubre | Feature |
|---|---|---|
| `home` | Abrir la tienda, ver el catálogo, elegir un producto. | `features/home.feature` |
| `product` | Detalle del producto y alta en el carro (confirmación del alert). | `features/product.feature` |
| `cart` | Carrito, formulario de compra y confirmación. | `features/purchase.feature` (flujo completo) |
| `navbar` | Barra de navegación, común a todas las páginas (Home, Cart...). | usada desde los demás |

Un flujo que cruza páginas (como `purchase.feature`) no necesita un archivo propio en `src/`: reutiliza los steps de cada página. Los steps de Cucumber son globales, así que un `.feature` puede mezclar steps de `home`, `product`, `cart` y `navbar`. Lo que sí hay que cuidar es **no repetir el texto de un step** entre dos archivos de steps.

## Estructura

```
src/
  locators/   <pagina>.locators.js   selectores
  actions/    <pagina>.actions.js    interacciones (sin aserciones)
  tasks/      <pagina>.task.js       flujos y aserciones
  steps/      <pagina>.Steps.js      steps de Cucumber
features/     <pagina>.feature       escenarios en Gherkin
data/                                datos de prueba en JSON
support/
  TestHooks.js        hooks: abre y cierra el navegador, adjunta evidencia
  session.js          navegador, contexto y página activa del escenario (getPage, getContext...)
  browser.Config.js   lanza el navegador y arma el contexto según las variables de entorno
  utils.js            screenshots, videos, trazas
  expect.js           expect de Playwright con timeout propio (EXPECT_TIMEOUT)
  __tests__/          tests del framework (resolución de DEVICE/VIEWPORT, sesión)
cucumber.json         carga automática de support, steps, locators, actions y tasks; reporter Allure
playwright.config.js  solo se usa para tomar dispositivos/viewports por nombre de proyecto
```

Alias de módulos (definidos en `package.json` y `jsconfig.json`; este último da el autocompletado y la navegación en el editor): `@locators`, `@actions`, `@tasks`, `@steps`, `@utils`, `@session`, `@expect`, `@data`.

### La sesión (`support/session.js`)

El navegador, el contexto y la página del escenario en curso viven en un único módulo, no en variables globales. El hook `Before` los carga y el resto del código los pide:

```js
const { getPage, getContext, getBrowser } = require('@session');
```

- **Error claro:** si se usa un locator o una action fuera de un escenario, falla con `No hay page activo: la sesión se abre en el hook Before...` en vez de un `undefined` difícil de rastrear.
- **Un solo punto de cambio:** si cambia cómo se obtiene la página, se toca `session.js` y nada más. También permite probar actions o tasks con otra página llamando a `setPage(...)`.
- **Popups:** si una acción abre una pestaña nueva, el hook llama a `setPage(popup)` y los locators siguientes ya apuntan a ella.
- `peekPage()`, `peekContext()` y `peekBrowser()` devuelven el valor o `null` sin lanzar error; los usan los hooks de limpieza y de evidencia.

## Variables de entorno

| Variable | Por defecto | Para qué sirve |
|---|---|---|
| `WEB_URL` | vacía | URL a la que navega `navigate()`. Si falta, lanza un error explícito. |
| `WEB_USERNAME` / `WEB_PASSWORD` | placeholders | Credenciales de prueba para los tests que las usen. |
| `HEADLESS` | ventana visible | `true` corre sin ventana. |
| `BROWSER_TYPE` | el del dispositivo, o `chromium` | `chromium`, `firefox` o `webkit`. Un iPhone corre en `webkit` salvo que lo fuerces. |
| `DEVICE` | sin definir (escritorio) | Dispositivo a emular: un proyecto de `playwright.config.js` (`MobileChrome`, `MobileSafari`) o cualquier dispositivo de Playwright (`Pixel 7`, `iPhone 14`, `iPad Pro 11`). Si no existe, falla con un mensaje claro. |
| `VIEWPORT` | sin definir | `ANCHOxALTO` (ej. `390x844`). Fuerza el tamaño de pantalla para probar responsive sin emular un dispositivo; con `DEVICE` pisa su tamaño. |
| `VIDEO` | desactivado | `true` graba un video por escenario en `output/videos/`. |
| `SCREENSHOT` | desactivado | `true` guarda captura al final de cada escenario. En un fallo se guarda siempre. |
| `TRACE` | desactivado | `true` activa trazas de Playwright; se guardan solo si el escenario falla. |
| `EXPECT_TIMEOUT` | `15000` | Milisegundos que esperan las aserciones (`expect`). Fuera del runner de Playwright el valor por defecto sería de 5 s. |
| `BLOCK_ADS` | desactivado | `true` aborta requests a redes de publicidad conocidas. |
| `IGNORE_HTTPS_ERRORS` | `false` | `true` acepta certificados inválidos. Solo para ambientes de prueba con certificado propio. |

Todas las variables se leen al ejecutar, así que funcionan tanto desde el entorno del proceso (`cross-env`, CI) como desde `.env`.

## Correr los tests

```bash
npm test                        # todos los features; deja output/report.json
npm run test:debug              # igual, con progreso en consola (también deja datos de Allure)
npm run test:local              # ventana visible, video y screenshots; genera el reporte
npm run test:headless           # sin ventana, video y screenshots; genera el reporte
npm run test:mobile             # MobileChrome (Pixel 5), headless; genera el reporte
npm run test:responsive         # escritorio con viewport 390x844; genera el reporte
npm run test:tag -- "@smoke"    # solo escenarios con ese tag
npm run test:parallel           # 3 workers en paralelo (cada uno es un proceso aparte)
npm run test:ci                 # como CI: reintenta 1 vez un escenario que falle
```

## Pruebas mobile y responsive

Se eligen solo con variables de entorno, sin tocar código:

```bash
# Emular un dispositivo (usa su navegador, viewport, user agent y touch)
DEVICE=MobileChrome npm test              # Pixel 5 en chromium
DEVICE="iPhone 14" npm test               # corre en webkit
DEVICE="Pixel 7" BROWSER_TYPE=chromium npm test

# Solo probar un tamaño de pantalla (breakpoints), sin emular dispositivo
VIEWPORT=390x844 npm test

# Un dispositivo con otro tamaño
DEVICE="Pixel 7" VIEWPORT=600x900 npm test
```

En PowerShell: `$env:DEVICE="iPhone 14"; npm test`. La lista completa de dispositivos está en la [documentación de Playwright](https://playwright.dev/docs/emulation#devices). Los dispositivos Apple necesitan `npx playwright install webkit`.

En CI, los workflows manuales reciben `DEVICE` como entrada (`chromium`, `MobileChrome` o `MobileSafari`).

## Reporte Allure

Cada corrida escribe los datos crudos en `output/allure-results/`. Para convertirlos en HTML:

```bash
npm run generate-report               # genera output/allure-report
npx allure open output/allure-report  # lo sirve en un servidor local
```

`test:local`, `test:headless` y `test:mobile` ya encadenan `generate-report`. `npm test` solo deja los datos crudos.

Qué queda en `output/`:

```
report.json         resultado de Cucumber
allure-results/     datos crudos de Allure
allure-report/      reporte HTML
screenshots/        capturas (siempre en fallos)
videos/             grabaciones (VIDEO=true)
traces/             trazas de escenarios fallidos (TRACE=true)
```

En un paso fallido el hook adjunta la captura al propio paso, además de la de fin de escenario.

## Calidad de código

```bash
npm run lint          # ESLint
npm run lint:fix
npm run format        # Prettier
npm run format:check
npm run typecheck     # tsc sobre el JS (checkJs), sin generar archivos
npm run test:unit     # tests del framework (node:test), sin navegador
```

- **Pre-commit (husky + lint-staged):** al hacer `git commit`, los `.js` y `.json` que cambiaste pasan por ESLint (con `--fix`) y Prettier. Se instala solo con `npm install` (script `prepare`).
- **Tests del framework:** `support/__tests__/` cubre cómo se resuelven `DEVICE`, `VIEWPORT` y `BROWSER_TYPE` y el comportamiento de la sesión. Corren en menos de un segundo porque no abren un navegador.
- **Reintentos:** `test:ci` usa `--retry 1`: un escenario que falla se repite una vez y el reporte lo marca como reintentado. Sirve para absorber fallas intermitentes sin esconderlas.
- **Paralelo:** `test:parallel` reparte los escenarios entre 3 procesos. `session.js` es seguro porque cada worker tiene su propio estado.

## CI (GitHub Actions)

| Workflow | Cuándo | Qué hace |
|---|---|---|
| `quality.yml` | push a `main` y pull requests | Lint, formato, typecheck y tests del framework. Falla antes de abrir navegadores. |
| `on-Push-Regression.yml` | push a `main` | Corre en chromium, firefox y webkit, sube la evidencia y publica el reporte Allure en GitHub Pages. |
| `on-Dispatch.yml` | manual | Elegís dispositivo, video y capturas. |
| `on-Dispatch_AllBrowsers.yml` | manual | Todos los navegadores. |
| `on-Dispatch_Mobile.yml` | manual | MobileChrome / MobileSafari. |

- **Evidencia aunque falle:** el reporte, las capturas y los videos se suben siempre, incluso si los tests fallan.
- **Reporte en Pages:** cada push publica un reporte Allure por navegador en `https://<usuario>.github.io/<repositorio>/` (`chromium/`, `firefox/`, `webkit/`), con el historial de corridas anteriores. Requiere Pages habilitado con la fuente "GitHub Actions".
- **Dependabot:** `.github/dependabot.yml` abre PRs semanales para actualizar las actions y las dependencias de npm, así los workflows no quedan desactualizados.

Los workflows definen `WEB_URL` en su bloque `env`, porque `.env` no se versiona. Para apuntar a otro ambiente, cambiá ese valor en el YAML o usá una variable del repositorio.

## Contribución

1. Hacé un fork y creá una rama: `git checkout -b feature/nueva-caracteristica`.
2. Seguí el patrón LAT y corré `npm run lint` antes de subir.
3. Abrí un pull request.

## Licencia

[MIT](https://opensource.org/licenses/MIT)
