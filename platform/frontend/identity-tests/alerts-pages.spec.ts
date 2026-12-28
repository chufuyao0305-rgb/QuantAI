import {test,expect} from '@playwright/test'
import {login,open,panel,rows,pick} from './helpers'

// Uses the real WeCom endpoint (with a key that does not exist) and real Tencent quotes; nothing is mocked.
test('Alerts pages: WeCom channel errcode, intraday scan with schedule lines and unified history',async({page,context})=>{
 test.setTimeout(240000)
 await login(page,'browser-alerts')
 // Channels page: add a WeCom bot, test it, toggle it.
 await open(page,'/alerts/channels')
 const create=panel(page,'webhook-create-panel')
 await expect(create).toContainText('企业微信群机器人不支持加签')
 await expect(page.getByText('每分钟最多接收 20 条消息')).toBeVisible()
 await create.getByLabel('名称',{exact:false}).first().fill('E2E 企业微信')
 await create.getByLabel('Webhook URL',{exact:false}).first().fill('https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=00000000-0000-0000-0000-000000000000')
 await expect(create.getByLabel('签名密钥',{exact:false})).toHaveCount(0)
 const [added]=await Promise.all([page.waitForResponse(r=>r.url().endsWith('/api/v1/alert-webhooks')&&r.request().method()==='POST'),create.getByRole('button',{name:'添加渠道',exact:false}).click()])
 expect(added.status(),await added.text()).toBe(201)
 const list=panel(page,'webhook-list-panel')
 const row=()=>rows(list).filter({hasText:'E2E 企业微信'})
 await expect(row()).toHaveCount(1)
 await expect(row()).not.toContainText('00000000-0000-0000-0000-000000000000')
 await expect(row()).toContainText('未发送')
 await row().getByRole('button',{name:/测试/}).click()
 await expect(page.getByText(/测试推送失败：errcode 93000/)).toBeVisible({timeout:30000})
 await expect(row()).toContainText('失败')
 await expect(row()).toContainText('errcode 93000')
 await page.screenshot({path:'test-results/alerts-channels.png',fullPage:true,animations:'disabled'})
 await row().getByRole('button',{name:/停用/}).click()
 await expect(row()).toContainText('未开启')
 await row().getByRole('button',{name:/启用/}).click()
 await expect(row()).toContainText('已开启')

 // Put real stop-loss / take-profit lines on the intraday schedule (kept disabled so the coordinator stays idle).
 const csrf=(await (await context.request.get('/api/v1/auth/csrf')).json()).data.csrf
 const headers={'Origin':new URL(page.url()).origin,'X-CSRF-Token':csrf}
 const saved=await context.request.put('/api/v1/task-schedules/by-kind/intraday_monitor',{headers,data:{enabled:false,params:{
  interval_minutes:15,drop_pct:4.0,surge_pct:5.0,push_webhook:true,
  stop_loss_prices:{'600519.SH':1.0},take_profit_prices:{'000001.SZ':1.0},
  trailing_stop_pct:2,trailing_lookback_days:20,
 }}})
 expect(saved.status(),await saved.text()).toBe(200)
 await open(page,'/tasks/schedules')
 await expect(page.getByLabel('intraday-trailing-stop')).toHaveValue('2')
 await expect(page.getByLabel('intraday-trailing-days')).toHaveValue('20')

 // Rules are evaluated on the close; the page says so and points to the intraday monitor.
 await open(page,'/alerts/rules')
 await expect(page.getByTestId('rules-eval-note')).toContainText('规则预警在收盘后评估')
 await expect(page.getByTestId('rules-eval-note').getByRole('link',{name:'前往盘中盯盘'})).toHaveAttribute('href',/\/alerts\/intraday$/)

 // Intraday page reads those lines and the manual scan sends them.
 await open(page,'/alerts/intraday')
 const config=panel(page,'intraday-config-panel')
 await expect(config).toContainText('600519.SH ¥1')
 await expect(config).toContainText('000001.SZ ¥1')
 await expect(config).toContainText('未开启')
 await expect(config).toContainText('自近 20 个交易日最高价回撤 2%')
 await expect(page.getByTestId('intraday-rules-note')).toContainText('按涨跌停幅度等比放大')
 const [scanned]=await Promise.all([page.waitForResponse(r=>r.url().endsWith('/api/v1/signals/intraday/scan')),config.getByRole('button',{name:/立即扫描/}).click()])
 expect(scanned.status(),await scanned.text()).toBe(200)
 const sent=scanned.request().postDataJSON()
 expect(sent.take_profit_prices).toEqual({'000001.SZ':1})
 expect(sent.stop_loss_prices).toEqual({'600519.SH':1})
 expect(sent.trailing_stop_pct).toBe(2)
 expect(sent.trailing_lookback_days).toBe(20)
 const result=(await scanned.json()).data
 console.log('intraday scan status',result.status,'quotes',result.quotes.map((q:{instrument_id:string;price:number;quote_at:string})=>`${q.instrument_id}@${q.price}@${q.quote_at}`).join(' '))
 await page.screenshot({path:'test-results/alerts-intraday.png',fullPage:true,animations:'disabled'})
 if(result.status==='market_closed'){
  await expect(page.getByText(/今日休市：最新行情时间为/)).toBeVisible()
 }else{
  expect(result.status).toBe('ok')
  await expect(page.getByText(/扫描完成：盯盘 2 只/)).toBeVisible()
  const quotes=panel(page,'intraday-quotes-panel')
  await expect(rows(quotes).filter({hasText:'000001'})).toContainText('触及止盈')
  await expect(rows(quotes).filter({hasText:'600519'})).not.toContainText('触及止损')
  // Trailing hits depend on the real 20-session highs; the table must show exactly what the scan returned.
  const trailed=(code:string)=>result.triggered.some((h:{instrument_id:string;event_kind:string})=>h.instrument_id.endsWith(code)&&h.event_kind==='trailing_stop')
  for(const code of ['000001','600519']){
   console.log('trailing',code,trailed(code))
   if(trailed(code)) await expect(rows(quotes).filter({hasText:code})).toContainText('移动止损')
   else await expect(rows(quotes).filter({hasText:code})).not.toContainText('移动止损')
  }
  const moves000001=trailed('000001')?2:1
  // The enabled WeCom channel rejects the bogus key; the page must say so instead of claiming success.
  await expect(page.getByText(/Webhook 推送失败：E2E 企业微信 errcode 93000/)).toBeVisible()
  await expect(rows(panel(page,'intraday-logs-panel')).filter({hasText:'000001'})).toHaveCount(moves000001)
  await expect(rows(panel(page,'intraday-logs-panel')).filter({hasText:'000001'}).filter({hasText:'触及止盈'})).toHaveCount(1)

  // Unified history lists the intraday move next to rule alerts and filters by type.
  await open(page,'/alerts/history')
  const history=panel(page,'alert-history-panel')
  const move=rows(history).filter({hasText:'000001'}).filter({hasText:'触及止盈'})
  await expect(move).toContainText('盘中异动')
  await expect(move).toContainText('无需确认')
  await pick(page,'类型','规则预警')
  await expect(rows(history).filter({hasText:'000001'})).toHaveCount(0)
  await pick(page,'类型','盘中异动')
  await expect(rows(history).filter({hasText:'000001'})).toHaveCount(moves000001)
  await page.screenshot({path:'test-results/alerts-history.png',fullPage:true,animations:'disabled'})
 }

 // Delete the channel.
 await open(page,'/alerts/channels')
 await row().getByRole('button',{name:/删除/}).click()
 await page.locator('.ant-popconfirm').getByRole('button',{name:/确\s*定|OK/}).click()
 await expect(row()).toHaveCount(0)
})
