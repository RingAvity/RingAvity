import { useState } from 'react'
import { desktop } from './common'
import { useText } from '../i18n'
export type Attachment = { file: File; image?: string; text?: string; truncated?: boolean }
export const images = /\.(jpe?g|png|webp)$/i
export const office = /\.(docx|xlsx?|pptx|zip)$/i
export const attachmentLimit = 20 * 1024 ** 2
export function supported(file: File) {
  return (
    images.test(file.name) ||
    /^image\/(png|jpeg|webp)$/.test(file.type) ||
    /\.(txt|md|csv|json|cif|mmcif|pdb|fa|fasta|faa)$/i.test(file.name) ||
    (!!desktop && office.test(file.name))
  )
}
export async function inspect(file: File): Promise<Attachment> {
  if (!file.size) throw Error('Empty file')
  if (file.size > attachmentLimit && !(desktop && /\.(txt|md|csv|json)$/i.test(file.name))) throw Error('File exceeds 20 MiB')
  if (images.test(file.name) || /^image\/(png|jpeg|webp)$/.test(file.type)) {
    const signature = new Uint8Array(await file.slice(0, 12).arrayBuffer())
    if (
      !(
        (signature[0] === 255 && signature[1] === 216) ||
        (signature[0] === 137 && signature[1] === 80) ||
        String.fromCharCode(...signature.slice(8)) === 'WEBP'
      )
    )
      throw Error('图片格式不匹配 / Invalid image')
    const img = await createImageBitmap(file)
    try {
      if (img.width * img.height > 40000000) throw Error('图像过大 / Image too large')
      const canvas = document.createElement('canvas')
      const scale = Math.min(1, 1920 / Math.max(img.width, img.height))
      canvas.width = Math.max(1, Math.round(img.width * scale))
      canvas.height = Math.max(1, Math.round(img.height * scale))
      const ctx = canvas.getContext('2d')!
      ctx.fillStyle = 'white'
      ctx.fillRect(0, 0, canvas.width, canvas.height)
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height)
      for (const quality of [0.9, 0.76, 0.56, 0.4]) {
        const image = canvas.toDataURL('image/jpeg', quality)
        if (image.length <= 1550000) return { file, image }
      }
      throw Error('请裁剪后重试 / Crop the image and retry')
    } finally {
      img.close()
    }
  }
  if (desktop && office.test(file.name))
    return { file, ...(await desktop.readOffice(file.name, new Uint8Array(await file.arrayBuffer()))) }
  if (/\.(txt|md|csv|json)$/i.test(file.name)) {
    const text = await file.slice(0, 250000).text()
    return { file, text: text.slice(0, 120000), truncated: text.length > 120000 || file.size > 250000 }
  }
  return { file }
}
export function DocumentButtons({ value, title }: { value: string; title: string }) {
  const t = useText()
  const [state, set] = useState('')
  if (!desktop) return null
  async function save(format: 'docx' | 'xlsx') {
    if (!desktop) return
    set('busy')
    try {
      const ok = await desktop.writeOffice(format, value, title)
      set(ok ? t('已保存', 'Saved') : '')
    } catch (e) {
      set(
        (e as Error).message.includes('EEXIST')
          ? t('文件已存在，请使用新名称另存。', 'Choose a different filename.')
          : t('保存未完成，请重试。', 'Could not save. Try again.'),
      )
    }
  }
  return (
    <>
      <button type="button" disabled={state === 'busy'} onClick={() => save('docx')}>
        {t('另存为 Word', 'Save Word')}
      </button>
      <button type="button" disabled={state === 'busy'} onClick={() => save('xlsx')}>
        {t('另存为 Excel', 'Save Excel')}
      </button>
      {state && state !== 'busy' && <span role="alert">{state}</span>}
    </>
  )
}
export function PreviewFile({ item, apply }: { item: Attachment; apply: (s: string) => void }) {
  const [value, edit] = useState(item.text || '')
  const t = useText()
  return (
    <div className="document-preview">
      <h2>{item.file.name}</h2>
      {item.image ? (
        <img src={item.image} alt={item.file.name} />
      ) : (
        <>
          {item.truncated && <p>{t('这里只显示已提取的部分内容。', 'Partial extraction only.')}</p>}
          <textarea
            aria-label={t('编辑附件摘录', 'Edit excerpt')}
            value={value}
            onChange={(e) => edit(e.target.value)}
          />
          <p>
            {t(
              '发送时只取摘录中的文字，不会改写原件。',
              'Only the excerpt will be sent. Your original stays unchanged.',
            )}
          </p>
          <div className="row-actions">
            <button className="solid" disabled={!value.trim()} onClick={() => apply(value)}>
              {t('使用此摘录', 'Use excerpt')}
            </button>
            <DocumentButtons value={value} title={item.file.name.replace(/\.\w+$/, '') + '-edited'} />
          </div>
        </>
      )}
    </div>
  )
}
