import { expect, test } from '@playwright/test'
import { readFile } from 'node:fs/promises'

function labelledPdf() {
  const message = 'BT /F1 12 Tf 45 720 Td (Name: Ananya Patel) Tj 0 -18 Td (Skills: TypeScript, React) Tj ET'
  const objects = [
    '<< /Type /Catalog /Pages 2 0 R >>', '<< /Type /Pages /Count 1 /Kids [3 0 R] >>',
    '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',
    '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
    `<< /Length ${message.length} >>\nstream\n${message}\nendstream`,
  ]
  let pdf = '%PDF-1.4\n'
  const offsets = objects.map((object, index) => {
    const offset = pdf.length
    pdf += `${index+1} 0 obj\n${object}\nendobj\n`
    return offset
  })
  const crossRef = pdf.length
  return Buffer.from(pdf + 'xref\n0 6\n0000000000 65535 f \n' +
    offsets.map(offset => `${String(offset).padStart(10, '0')} 00000 n \n`).join('') +
    `trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n${crossRef}\n%%EOF\n`)
}

test('candidate can build an approved application, record a portal submission and see analytics', async ({ page }, info) => {
  const consoleErrors: string[] = []
  page.on('pageerror', error => consoleErrors.push(error.message))
  await page.goto('/')
  await page.getByLabel('Email').fill('ananya@example.com')
  await page.getByLabel('Password').fill('demo-browser-password')
  await page.getByRole('button', {name:'Sign in'}).click()
  await expect(page.getByRole('heading', {name:'Welcome, Ananya'})).toBeVisible()
  await expect(page.getByText('9', {exact:true}).first()).toBeVisible()
  await page.getByRole('link', {name:'Candidate profile', exact:true}).click()
  await page.getByRole('button', {name:'Upload resume'}).click()
  await page.getByLabel('PDF file').setInputFiles({name:'fictional-resume.pdf', mimeType:'application/pdf', buffer:labelledPdf()})
  await page.getByRole('button', {name:'Upload PDF', exact:true}).click()
  await expect(page.getByText('Resume uploaded. Review the extracted information.')).toBeVisible()
  await expect(page.getByText('TypeScript', {exact:true})).toBeVisible()
  await page.getByLabel('Verification for TypeScript').selectOption('verified')
  await expect(page.getByLabel('Verification for TypeScript')).toHaveValue('verified')
  await page.getByRole('link', {name:'Discover jobs', exact:true}).click()
  await page.getByRole('link', {name:'Backend Engineer', exact:true}).click()
  await expect(page.getByRole('heading', {name:'Eligibility and match'})).toBeVisible()
  if (process.env.CAPTURE_DEMO) await page.screenshot({path:info.outputPath('job-match.png'), animations:'disabled'})
  await page.getByRole('button', {name:'Open tracking record'}).click()
  await page.getByRole('button', {name:'Shortlist vacancy'}).click()
  await expect(page.getByText('Added to your shortlist.')).toBeVisible()
  await expect(page.getByRole('button', {name:'Create delivery preview'})).toBeDisabled()
  await expect(page.getByText('Approve a resume for this vacancy in')).toBeVisible()
  await page.getByRole('link', {name:'View vacancy'}).click()
  await page.getByRole('button', {name:'Prepare application', exact:true}).click()
  await expect(page.getByRole('heading', {name:'Draft materials'})).toBeVisible()
  await page.getByRole('button', {name:'Edit draft'}).click()
  await page.getByLabel('Resume detail').selectOption('concise')
  await page.getByRole('button', {name:'Save draft edits'}).click()
  await expect(page.getByLabel('Resume version').locator('option').filter({hasText:'Version 2'})).toHaveCount(1)
  await page.getByRole('button', {name:'Compare', exact:true}).click()
  await expect(page.getByLabel('Compare from')).toBeVisible()
  await page.getByRole('button', {name:'Approve resume version'}).click()
  await expect(page.getByRole('button', {name:'Prepare delivery', exact:true})).toBeVisible()
  await page.getByRole('link', {name:'Application tracker', exact:true}).click()
  await page.getByRole('link', {name:/Backend Engineer.*Northstar Loom/}).click()
  await expect(page.getByLabel('Approved preparation').locator('option:checked')).toHaveText('Backend Engineer · v2')
  await page.getByRole('button', {name:'Create delivery preview'}).click()
  await expect(page.getByRole('heading', {name:'Prepared form answers'})).toBeVisible()
  await page.getByRole('link', {name:'Approval queue', exact:true}).click()
  await page.getByRole('link', {name:/Backend Engineer ·|Backend Engineer.*Northstar Loom/}).click()
  await page.getByRole('button', {name:'Approve delivery draft'}).click()
  const [download] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', {name:'resume-v2.pdf'}).click()])
  const pdfPath = await download.path()
  expect((await readFile(pdfPath)).subarray(0, 4).toString()).toBe('%PDF')
  await page.getByLabel('Submission confirmation').fill('Fictional browser test confirmation')
  await page.getByRole('button', {name:'Record confirmed submission'}).click()
  await expect(page.getByText('Submission confirmation saved.')).toBeVisible()
  const time = new Date()
  time.setDate(time.getDate() + 2)
  time.setHours(10, 30, 0, 0)
  const local = new Date(time.getTime() - time.getTimezoneOffset() * 60000).toISOString().slice(0, 16)
  await page.getByLabel('Interview date and time').fill(local)
  await page.getByLabel('Outcome note').fill('Fictional interview event for this test')
  await page.getByRole('button', {name:'Save outcome'}).click()
  await expect(page.getByText('Outcome saved.')).toBeVisible()
  await page.getByLabel('Follow-up date and time').fill(local)
  await page.getByLabel('Reminder note').fill('Fictional follow-up')
  await page.getByRole('button', {name:'Save reminder'}).click()
  await expect(page.getByText('Follow-up saved.')).toBeVisible()
  await page.getByRole('link', {name:'Calendar', exact:true}).click()
  if (time.getMonth() !== new Date().getMonth()) await page.getByRole('button', {name:'Next month'}).click()
  await expect(page.getByRole('link', {name:/Interview · Northstar Loom/})).toBeVisible()
  await page.getByRole('link', {name:'Analytics', exact:true}).click()
  await expect(page.getByText('1 of 1 confirmed submissions').first()).toBeVisible()
  await page.getByRole('link', {name:'Overview', exact:true}).click()
  await expect(page.getByRole('heading', {name:'Recommended jobs'})).toBeVisible()
  await expect(page.getByText('1 of 1 confirmed submissions').first()).toBeVisible()
  if (process.env.CAPTURE_DEMO) await page.screenshot({path:info.outputPath('overview.png'), animations:'disabled', fullPage:true})
  expect(consoleErrors).toEqual([])
})

test('mobile layout exposes navigation and uses real data', async ({ page }) => {
  await page.setViewportSize({width: 390, height: 844})
  await page.goto('/')
  await page.getByLabel('Email').fill('ananya@example.com')
  await page.getByLabel('Password').fill('demo-browser-password')
  await page.getByRole('button', {name:'Sign in'}).click()
  await expect(page.getByRole('heading', {name:'Welcome, Ananya'})).toBeVisible()
  await page.getByRole('button', {name:'Open navigation'}).click()
  await page.getByRole('link', {name:'Recommended', exact:true}).click()
  await expect(page.getByRole('heading', {name:'Recommended jobs'})).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
})
