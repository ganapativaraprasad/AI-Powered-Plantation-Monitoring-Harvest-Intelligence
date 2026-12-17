import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import { mkdir } from 'node:fs/promises'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const { chromium } = await import(process.env.PLANTATION_PLAYWRIGHT || 'playwright')
const root = fileURLToPath(new URL('../../', import.meta.url))
const web = 'http://127.0.0.1:5178'
const base = 'http://127.0.0.1:8008/api/v1'
const password = randomBytes(24).toString('hex')
const screenshotDir = path.resolve(process.argv[2] || path.join(root, 'backend/runtime/farmer-screenshots'))
await mkdir(screenshotDir, {recursive:true})
const env = {...process.env, PLANTATION_TEST_PASSWORD:password, JWT_SECRET_KEY:randomBytes(48).toString('hex'),
  MONGODB_DATABASE:'plantation_browser_test_'+randomBytes(12).toString('hex'),
  VITE_API_BASE_URL:base, APP_ENV:'development'}
const children = [
  spawn('.venv/bin/python',['-B','-m','backend.tests.farmer_browser_fixture'],{cwd:root,env,stdio:'inherit'}),
  spawn(process.execPath,['node_modules/vite/bin/vite.js','--host','127.0.0.1','--port','5178','--strictPort'],{
    cwd:path.join(root,'frontend'),env,stdio:'inherit',
  }),
]
async function wait(url) {
  for(let attempt=0;attempt<80;attempt++){
    if(await fetch(url).then(r=>r.ok).catch(()=>false))return
    await new Promise(resolve=>setTimeout(resolve,200))
  }
  throw new Error('Local fixture did not start: '+url)
}
let browser
try {
  await Promise.all([wait(web),wait(base+'/health')])
  browser=await chromium.launch({headless:true})
  const page=await browser.newPage({viewport:{width:1440,height:1000}})
  function screenshot(name,target=page){return target.screenshot({path:path.join(screenshotDir,name+'.png'),fullPage:true})}
  async function signIn(target,identity){
    await target.getByRole('textbox',{name:'Email, Farmer ID or demo username'}).fill(identity)
    await target.locator('input[name=password]').fill(password)
    await target.getByRole('button',{name:'Continue'}).click()
  }
  async function fill(target,label,value){await target.getByLabel(label,{exact:true}).fill(value)}
  const address={'State *':'Andhra Pradesh','District *':'West Godavari','Mandal *':'Palakollu','Village *':'Example Village'}
  async function fillAddress(){
    for(const [label,value] of Object.entries(address))await fill(page,label,value)
  }

  await page.goto(web)
  await signIn(page,'supervisor')
  await page.getByRole('link',{name:'Farmers',exact:true}).click()
  await page.getByRole('link',{name:'Create Farmer'}).click()
  await fill(page,'Full Name *','Ramesh Kumar')
  await fill(page,'Mobile Number *','9888888888')
  await fillAddress()
  await screenshot('02-create-farmer')
  await page.getByRole('button',{name:'Save and Add Farm'}).click()
  await page.getByRole('heading',{name:'Add Farm',exact:true}).waitFor()
  await fill(page,'Farm Name *','Kumar Oil Palm Farm')
  await fill(page,'Land Area *','12')
  await fillAddress()
  await page.getByRole('button',{name:'Add Section'}).click()
  await fill(page,'Section Name *','North block')
  await fill(page,'Section Area','3')
  await page.getByRole('button',{name:'Save',exact:true}).click()
  await page.getByRole('heading',{name:'Kumar Oil Palm Farm'}).waitFor()
  await screenshot('05-farm-360')
  await page.getByRole('link',{name:'Survey Areas',exact:true}).click()
  await page.getByRole('button',{name:/Kumar Oil Palm Farm/}).click()
  await page.getByText('Location missing',{exact:true}).last().waitFor()
  const polygon={type:'Polygon',coordinates:[[[81.670,16.552],[81.673,16.552],[81.673,16.554],[81.670,16.554],[81.670,16.552]]]}
  await page.locator('input[type=file]').setInputFiles({name:'farm.geojson',mimeType:'application/geo+json',buffer:Buffer.from(JSON.stringify(polygon))})
  await page.getByText('Parcel boundary',{exact:true}).waitFor()
  await page.reload()
  await page.locator('.land-group').click()
  await page.getByRole('heading',{name:'Example Village',exact:true}).waitFor()
  const parcel=page.locator('.leaflet-overlay-pane path').first()
  await parcel.waitFor()
  const box=await parcel.boundingBox()
  await parcel.click({position:{x:box.width*.25,y:box.height*.5}})
  await page.getByRole('heading',{name:'Kumar Oil Palm Farm',exact:true}).waitFor()
  await page.locator('.leaflet-tile-loaded').first().waitFor({timeout:15000})
  await screenshot('10-survey-land-map')
  await page.setViewportSize({width:390,height:844})
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),390)
  await screenshot('11-survey-land-map-mobile')
  await page.setViewportSize({width:1440,height:1000})
  await page.getByLabel('Search lands').fill('no such village')
  await page.getByText('No matching records.').waitFor()
  assert.equal(await page.locator('.leaflet-overlay-pane path').count(),0)
  await page.getByRole('button',{name:'Clear',exact:true}).click()
  await page.getByLabel('Farm Status',{exact:true}).selectOption('inactive')
  await page.getByText('No matching records.').waitFor()
  await page.getByRole('button',{name:'Clear',exact:true}).click()
  await page.getByLabel('Farmer',{exact:true}).selectOption({index:1})
  await page.getByLabel('District',{exact:true}).selectOption('West Godavari')
  await page.getByRole('button',{name:/Kumar Oil Palm Farm/}).waitFor()
  await page.getByRole('link',{name:'Farmers',exact:true}).first().click()
  await fill(page,'Search','Rame')
  await Promise.all([
    page.waitForResponse(response=>response.url().includes('/farmers?q=Rame')&&response.ok()),
    page.getByRole('button',{name:'Go',exact:true}).click(),
  ])
  await page.getByRole('link',{name:'Ramesh Kumar',exact:true}).waitFor()
  await screenshot('01-farmers-directory')
  await page.getByRole('link',{name:'Ramesh Kumar',exact:true}).click()
  await page.getByRole('heading',{name:'Ramesh Kumar'}).waitFor()
  await screenshot('03-farmer-360')
  await page.getByRole('link',{name:'Farms',exact:true}).click()
  await page.getByRole('link',{name:'Kumar Oil Palm Farm',exact:true}).waitFor()
  await screenshot('04-farmer-farms')
  await page.getByRole('link',{name:'Profile Details',exact:true}).click()
  await page.getByRole('button',{name:'Generate activation link'}).click()
  await page.getByLabel('Activation link',{exact:true}).waitFor()
  const invitation=await page.getByLabel('Activation link',{exact:true}).inputValue()
  const farmerId=await page.locator('.farmer-breadcrumb [aria-current=page]').textContent()
  await page.getByRole('link',{name:'Farmers',exact:true}).last().click()
  assert.equal(await page.getByLabel('Search',{exact:true}).inputValue(),'Rame')
  await page.getByRole('button',{name:'Clear',exact:true}).click()
  await page.getByRole('combobox',{name:'Registered By',exact:true}).press('F4')
  const help=page.getByRole('dialog')
  await help.getByRole('radio').first().waitFor()
  await screenshot('06-value-help')
  await help.getByRole('radio').first().check()
  await help.getByRole('button',{name:'Select',exact:true}).click()
  await page.getByRole('combobox',{name:'Registered By',exact:true}).getAttribute('aria-expanded')
  await page.getByRole('link',{name:'Upload Images',exact:true}).click()
  assert.equal(await page.getByRole('button',{name:'Continue to upload'}).isDisabled(),true)
  const picker=page.getByRole('combobox',{name:'Farmer *',exact:true})
  await picker.fill('Ram')
  await page.getByRole('option',{name:/Ramesh Kumar/}).waitFor()
  await picker.press('ArrowDown')
  await picker.press('Enter')
  assert.equal(await picker.inputValue(),'Ramesh Kumar')
  const farmPicker=page.getByRole('combobox',{name:'Farm *',exact:true})
  assert.equal(await farmPicker.isEnabled(),true)
  await farmPicker.fill('Kumar')
  await page.getByRole('option',{name:/Kumar Oil Palm Farm/}).click()
  await picker.fill('different')
  assert.equal(await farmPicker.isDisabled(),true)

  assert.equal(await page.getByRole('button',{name:'Continue to upload'}).isDisabled(),true)
  await picker.fill('Ram')
  await page.getByRole('option',{name:/Ramesh Kumar/}).click()
  await farmPicker.fill('Kumar')
  await page.getByRole('option',{name:/Kumar Oil Palm Farm/}).click()
  await page.getByRole('button',{name:'Continue to upload'}).click()
  const context=page.locator('.survey-context')
  await context.getByText('Ramesh Kumar',{exact:false}).waitFor()
  await page.getByLabel('Upload top-view images').setInputFiles({name:'palm.png',mimeType:'image/png',
    buffer:Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAIAAAACACAIAAABMXPacAAAA+UlEQVR4nO3RQQ0AIAzAwGlABDqRjow9ekkFNLk572qxWT+IBwBAOwAA2gEA0A4AgHYAALQDAKAdAADtAABoBwBAOwAA2gEA0A4AgHYAALQDAKAdAADtAABoBwBAOwAA2gEA0A4AgHYAALQDAKAdAADtAABoBwBAOwAA2gEA0A4AgHYAALQDAKAdAADtAABoBwBAOwAA2gEA0A4AgHYAALQDAKAdAADtAABoBwBAOwAA2gEA0A4AgHYAALQDAKAdAADtAABoBwBAOwAA2gEA0A4AgHYAALQDAKAdAADtAABoBwBAOwAA2gEA0A4AgHYAALQDAKAdAADtPjvxArP5ydATAAAAAElFTkSuQmCC','base64')})
  await page.getByText('Images uploaded.',{exact:true}).waitFor()
  const uploadUrl=page.url()
  await page.getByRole('navigation',{name:'Main navigation'}).getByRole('link',{name:'Upload Images'}).click()
  await picker.fill('Ram')
  await page.getByRole('option',{name:/Ramesh Kumar/}).click()
  await farmPicker.fill('Kumar')
  await page.getByRole('option',{name:/Kumar Oil Palm Farm/}).click()
  await page.getByRole('link',{name:'Resume a survey'}).click()
  await page.getByRole('link',{name:'Open upload'}).click()
  assert.equal(page.url(),uploadUrl)
  await page.reload()
  await context.getByRole('link',{name:'Kumar Oil Palm Farm'}).click()
  await page.getByRole('link',{name:'Images',exact:true}).click()
  await page.getByText('palm.png',{exact:true}).waitFor()

  const mobile=await browser.newPage({viewport:{width:390,height:844},isMobile:true,hasTouch:true})
  await mobile.goto(invitation)
  await fill(mobile,'New Password',password)
  await fill(mobile,'Confirm Password',password)
  await mobile.getByRole('button',{name:'Activate',exact:true}).click()
  await mobile.getByRole('button',{name:'Sign in',exact:true}).click()
  await signIn(mobile,farmerId)
  await mobile.getByRole('heading',{name:'Overview'}).waitFor()
  await screenshot('07-farmer-mobile',mobile)
  assert.equal(await mobile.evaluate(()=>document.documentElement.scrollWidth),390)
  await mobile.getByRole('button',{name:'Open navigation'}).click()
  await mobile.getByRole('link',{name:'My Farms',exact:true}).first().click()
  await mobile.getByRole('link',{name:'Kumar Oil Palm Farm'}).click()
  await mobile.getByRole('link',{name:'Surveys',exact:true}).click()
  await mobile.getByRole('link',{name:'Create Survey'}).click()
  await mobile.getByRole('button',{name:'Save',exact:true}).click()
  await mobile.getByRole('heading',{name:'Upload Survey Images'}).waitFor()
  await mobile.getByRole('button',{name:'తెలుగు',exact:true}).click()
  assert.equal(await mobile.locator('html').getAttribute('lang'),'te')
  await mobile.getByRole('button',{name:'మెనూ తెరవండి'}).click()
  await mobile.getByRole('link',{name:'నా సర్వేలు',exact:true}).first().click()
  await mobile.getByRole('heading',{name:'నా సర్వేలు',exact:true}).waitFor()
  await screenshot('08-my-surveys-telugu',mobile)

  const manager=await browser.newPage({viewport:{width:1440,height:1000}})
  await manager.goto(web)
  await signIn(manager,'manager')
  await manager.getByRole('link',{name:'Farmers',exact:true}).click()
  await manager.getByRole('link',{name:'Ramesh Kumar',exact:true}).click()
  await manager.getByRole('link',{name:'Farms',exact:true}).click()
  await manager.getByRole('link',{name:'Kumar Oil Palm Farm'}).click()
  await manager.getByRole('link',{name:'Harvests',exact:true}).click()
  await manager.getByRole('button',{name:'Record Historical Harvest',exact:true}).click()
  await fill(manager,'Actual Harvest Date *','2026-11-29')
  await fill(manager,'Harvest Quantity *','1200')
  await fill(manager,'Event Reference *','browser-fixture-01')
  await fill(manager,'Historical record note *','Browser test fixture')
  await manager.getByRole('button',{name:'Save',exact:true}).click()
  await manager.getByText('Historical entry',{exact:true}).waitFor()
  await screenshot('09-farm-harvest-history',manager)
  console.log('Farmer browser workflow passed. Screenshots: '+screenshotDir)
} finally {
  if(browser)await browser.close()
  await Promise.all(children.map(child=>new Promise(resolve=>{
    if(child.exitCode!==null)return resolve()
    child.once('exit',resolve)
    child.kill('SIGTERM')
  })))
}
