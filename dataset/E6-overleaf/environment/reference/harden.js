// Build-time, fail-closed patch for the pinned CE version.
const fs = require('fs')
const path = '/overleaf/services/clsi/app/js/LocalCommandRunner.js'
const text = fs.readFileSync(path, 'utf8')
const before = 'spawn(command[0], command.slice(1), {'
if (text.split(before).length !== 2) throw new Error('Unexpected LocalCommandRunner version')
fs.writeFileSync(path, text.replace(before, "spawn('/opt/benchmark/compile-sandbox', command, {"))
