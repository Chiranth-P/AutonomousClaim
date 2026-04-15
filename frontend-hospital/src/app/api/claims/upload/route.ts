/**
 * Next.js streaming upload proxy.
 * Pipes multipart/form-data directly to FastAPI without buffering.
 * This bypasses Next.js body parser which strips multipart content.
 */
export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

const BACKEND = process.env.NEXT_PUBLIC_BACKEND_URL || 'http://localhost:8301'

export async function POST(request: Request) {
  try {
    const url    = new URL(request.url)
    const params = url.searchParams.toString()
    const target = `${BACKEND}/api/claims/upload${params ? '?' + params : ''}`

    // Forward auth header
    const headers: Record<string, string> = {}
    const auth = request.headers.get('authorization')
    if (auth) headers['authorization'] = auth

    // Forward content-type with boundary (critical for multipart)
    const ct = request.headers.get('content-type')
    if (ct) headers['content-type'] = ct

    // Stream body directly — do NOT use request.json() or request.text()
    const body = await request.arrayBuffer()

    const resp = await fetch(target, {
      method:  'POST',
      headers,
      body,
    })

    const responseText = await resp.text()
    let data: unknown
    try {
      data = JSON.parse(responseText)
    } catch {
      data = { detail: responseText }
    }

    return new Response(JSON.stringify(data), {
      status:  resp.status,
      headers: { 'Content-Type': 'application/json' },
    })
  } catch (e: unknown) {
    const msg = e instanceof Error ? e.message : 'Proxy error'
    return new Response(JSON.stringify({ detail: msg }), {
      status:  500,
      headers: { 'Content-Type': 'application/json' },
    })
  }
}
