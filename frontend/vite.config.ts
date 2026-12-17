import { defineConfig } from 'vitest/config'
import type { Plugin } from 'vite'
import react from '@vitejs/plugin-react'
import { mkdirSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { fileURLToPath } from 'node:url'
import { dirname, resolve } from 'node:path'

const HERE = dirname(fileURLToPath(import.meta.url))

// На Windows Vitest не удаляет свою папку в %TEMP% и молчит — у прогона свой TEMP, папки мёртвых pid
// подметает следующий старт. Конфиг читается до проекта Vitest: tmpdir() там уже новый.
if (process.env.VITEST) isolateVitestTemp()

function isolateVitestTemp() {
  const base = resolve(tmpdir(), 'dp-vitest')
  mkdirSync(base, { recursive: true })
  for (const name of readdirSync(base)) {
    const pid = Number(name)
    if (pid && pid !== process.pid && !alive(pid)) {
      rmSync(resolve(base, name), { recursive: true, force: true, maxRetries: 3 })
    }
  }
  const own = resolve(base, String(process.pid))
  mkdirSync(own, { recursive: true })
  process.env.TEMP = process.env.TMP = process.env.TMPDIR = own
  process.on('exit', () => {
    try {
      rmSync(own, { recursive: true, force: true, maxRetries: 5 })
    } catch {
      // не удалилось — подметёт следующий прогон по мёртвому pid
    }
  })
}

function alive(pid: number) {
  try {
    process.kill(pid, 0)
    return true
  } catch (e) {
    return (e as NodeJS.ErrnoException).code === 'EPERM'
  }
}

// Сборка кладёт результат прямо в статику движка, а не в dist/: её уже берёт --add-data сборки exe.
const ENGINE_STATIC = resolve(HERE, '../bot/app/static')

// Порт песочницы `dev up`; не 8088: там установленная программа с настоящей картотекой.
const DEV_ENGINE = 'http://127.0.0.1:8099'

// Имена сборки без хеша: маршрут /static/{kind}/{name} пропускает только [a-z0-9_-], и хеш Vite
// с заглавными дал бы 404 — пустую страницу без ошибки в логе. Кеш сбрасывает `?v=` адреса.
const ASSET_RULE = /^[a-z0-9_-]+$/

// three.js — отдельной копией, не импортом из src: inlineDynamicImports вклеил бы 340 КБ в каждую
// страницу, а клиент берёт его import() только для вида 3D.
const THREE_DIR = resolve(HERE, 'node_modules/three/build')
const THREE_OUT_DIR = resolve(ENGINE_STATIC, 'js')
function copyThree() {
  return {
    name: 'dentpilot-copy-three',
    closeBundle() {
      mkdirSync(THREE_OUT_DIR, { recursive: true })
      // карт рядом нет: ссылка на них дала бы 404
      const strip = (s: string) => s.replace(/\/\/# sourceMappingURL=\S+\s*$/gm, '')
      const core = readFileSync(resolve(THREE_DIR, 'three.core.min.js'), 'utf8')
      writeFileSync(resolve(THREE_OUT_DIR, 'three-core.js'), strip(core))
      const main = readFileSync(resolve(THREE_DIR, 'three.module.min.js'), 'utf8')
      // ядро модуль импортирует, а имя с точками маршрут не пропустит — указатель переписан
      const rewired = strip(main).replaceAll('./three.core.min.js', './three-core.js')
      if (rewired.includes('three.core.min.js')) throw new Error('three.js: остался импорт three.core.min.js')
      writeFileSync(resolve(THREE_OUT_DIR, 'three.js'), rewired)
    },
  }
}

// Модели зубов (~0,5 МБ чисел, пишет scripts/teeth/bake.py) — копией, как three.js: в бандле
// грузились бы с каждой страницей.
const TEETH_SRC = resolve(HERE, 'models/teeth.js')
function copyTeeth() {
  return {
    name: 'dentpilot-copy-teeth',
    closeBundle() {
      mkdirSync(THREE_OUT_DIR, { recursive: true })
      writeFileSync(resolve(THREE_OUT_DIR, 'teeth.js'), readFileSync(TEETH_SRC, 'utf8'))
    },
  }
}

// Чьи пакеты вошли в бандл и какой версии: по списку scripts/licenses.py собирает тексты лицензий.
const PARTS_DIR = resolve(HERE, '../build')
function bundleParts(): Plugin {
  return {
    name: 'dentpilot-bundle-parts',
    generateBundle(_, bundle) {
      const parts: Record<string, string> = {}
      const add = (dir: string, name: string) => {
        parts[name] = JSON.parse(readFileSync(`${dir}/package.json`, 'utf8')).version
      }
      add(resolve(HERE, 'node_modules/three'), 'three')
      for (const chunk of Object.values(bundle)) {
        if (chunk.type !== 'chunk') continue
        for (const [id, mod] of Object.entries(chunk.modules)) {
          if (mod.renderedLength === 0) continue
          const path = id.replaceAll('\\', '/')
          const own = /^.*\/node_modules\/((?:@[^/]+\/)?[^/]+)(?=\/)/.exec(path)
          // «\0имя/…» — вставка самого сборщика (помощники Vite и Rolldown): это тоже чужой код
          const tool = /^\0([\w-]+)/.exec(path)
          if (own) add(own[0].replace(/^\0/, ''), own[1])
          else if (tool) add(resolve(HERE, 'node_modules', tool[1]), tool[1])
        }
      }
      mkdirSync(PARTS_DIR, { recursive: true })
      writeFileSync(resolve(PARTS_DIR, 'bundle-parts.json'), JSON.stringify(parts, Object.keys(parts).sort(), 1) + '\n')
    },
  }
}

export default defineConfig({
  plugins: [react(), copyThree(), copyTeeth(), bundleParts()],

  // Тесты компонентов: jsdom вместо браузера, только src/**/*.test.{ts,tsx}.
  // Подмена движка в них — фикстуры ТОЛЬКО тестов (§26): бандл ничего из
  // этого не видит, входная точка сборки — main.tsx.
  test: {
    environment: 'jsdom',
    include: ['src/**/*.test.{ts,tsx}'],
    // предел ожидания findBy/waitFor — см. src/test/setup.ts
    setupFiles: ['src/test/setup.ts'],
  },

  build: {
    outDir: ENGINE_STATIC,
    // не чистить: в каталоге и статика самого движка (panel.css, шрифты)
    emptyOutDir: false,
    // Карты кода нет: `bundle.js.map` маршрут не пропустит (две точки), а мегабайт уехал бы в exe.
    // Отладка у клиники — сборка с DP_SOURCEMAP=1.
    sourcemap: process.env.DP_SOURCEMAP === '1',
    rollupOptions: {
      // вход — модуль, не index.html: страницу отдаёт движок, index.html нужен только `vite dev`
      input: resolve(HERE, 'src/main.tsx'),
      output: {
        // Ни разбиения на чанки, ни ленивых кусков: каждый лишний файл — это
        // ещё одно имя, которое обязано пройти шаблон маршрута выше.
        inlineDynamicImports: true,
        entryFileNames: 'js/bundle.js',
        assetFileNames(info) {
          const name = info.names?.[0] ?? (info as { name?: string }).name ?? ''
          if (name.endsWith('.css')) return 'css/bundle.css'
          throw new Error(
            `Файл «${name}» не переживёт маршрут /static/{kind}/{name}: ` +
            'он пропускает только css, js и fonts с именем ' +
            `${ASSET_RULE} и без вложенных папок. Не импортируй двоичную ` +
            'статику из React — шрифты уже отдаёт движок.',
          )
        },
      },
    },
  },

  server: {
    // Разработка идёт через прокси на песочницу, чтобы origin у браузера был
    // ОДИН. Тогда кука admin_auth (samesite=lax) доходит, а same_origin_post
    // не отвергает POST — ровно те два условия, на которых держится вход.
    proxy: Object.fromEntries(
      ['/api', '/admin', '/static', '/health', '/clinic-logo'].map((p) => [
        p,
        { target: DEV_ENGINE, changeOrigin: false },
      ]),
    ),
  },
})
