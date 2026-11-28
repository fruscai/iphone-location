const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const source = fs.readFileSync(__dirname + '/app.js', 'utf8');
const context = vm.createContext({zoom: 15});
vm.runInContext(source.slice(source.indexOf('function project('), source.indexOf('function drawMap(')), context);
for (const [latitude, longitude] of [[0,0], [33.2925,44.065], [37.9383,-122.4894], [-33.8688,151.2093], [80,179.99], [-80,-179.99]]) {
  const point = context.project(latitude, longitude);
  const actual = context.unproject(point.x, point.y);
  assert.ok(Math.abs(actual.latitude - latitude) < 1e-8, 'Latitude survives map selection');
  assert.ok(Math.abs(actual.longitude - longitude) < 1e-8, 'Longitude survives map selection');
}
const size = 256 * 2 ** context.zoom;
assert.equal(context.unproject(size/2, size/2).longitude, 0);
assert.equal(context.unproject(size/2, size/2).latitude, 0);
assert.ok(Math.abs(context.unproject(size+1, size/2).longitude + 180) < .001);
assert.ok(Number.isFinite(context.project(90, 0).y));
console.log('Map selection: hemispheres, dateline, poles and map center passed.');
