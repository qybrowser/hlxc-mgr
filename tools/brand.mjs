// Compile the same Lucide Boxes mark for the web UI and native Windows resources.
import { writeFileSync, copyFileSync } from 'node:fs'
import { Resvg } from '@resvg/resvg-js'
import { h } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { Boxes } from 'lucide-vue-next'

const mark = await renderToString(h(Boxes, { size: 24, color: 'white', 'stroke-width': 2 }))
const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="36" height="36" viewBox="0 0 36 36">
  <rect width="36" height="36" rx="10" fill="#0c8277"/>
  <g transform="translate(6 6)">${mark}</g>
</svg>`
writeFileSync('shared/ui/brand.svg', svg)
copyFileSync('node_modules/lucide-vue-next/LICENSE', 'client/brand-license.txt')
const sizes = [16, 20, 24, 32, 40, 48, 64, 96, 128, 256]
const header = Buffer.alloc(6 + sizes.length * 16)
header.writeUInt16LE(1, 2)
header.writeUInt16LE(sizes.length, 4)
let offset = header.length
const frames = sizes.map((size, i) => {
  const png = new Resvg(svg, { fitTo: { mode: 'width', value: size } }).render().asPng()
  const at = 6 + 16 * i
  header[at] = header[at + 1] = size % 256
  header.writeUInt16LE(1, at + 4)
  header.writeUInt16LE(32, at + 6)
  header.writeUInt32LE(png.length, at + 8)
  header.writeUInt32LE(offset, at + 12)
  offset += png.length
  return png
})
writeFileSync('client/workbench.ico', Buffer.concat([header, ...frames]))
