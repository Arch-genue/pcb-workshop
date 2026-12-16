import {build} from 'esbuild'
import {readFileSync, writeFileSync} from 'node:fs'
import {zipSync} from 'fflate'

const bundle = await build({
  entryPoints: ['index.js'], platform: 'browser', format: 'iife',
  globalName: 'edaEsbuildExportName', bundle: true, write: false,
  minify: true, target: 'es2022', legalComments: 'eof'
})
const files = {'dist/index.js': bundle.outputFiles[0].contents}
for (const name of ['extension.json','README.md']) files[name] = readFileSync(name)
for (const path of ["fflate/LICENSE","pdf-lib/LICENSE.md","@pdf-lib/upng/LICENSE","@pdf-lib/standard-fonts/LICENSE.md","pako/LICENSE","tslib/LICENSE.txt","tslib/CopyrightNotice.txt"]) {
  files["licenses/"+path] = readFileSync("node_modules/"+path)
}
files['LICENSE']=readFileSync('LICENSE')
writeFileSync('pcb-workshop.eext', zipSync(files,{mtime:new Date(2026,0,1)}))
