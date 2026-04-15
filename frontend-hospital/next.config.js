/** @type {import('next').NextConfig} */
const nextConfig = {
  async rewrites() {
    return [
      // Skip /api/claims/upload — handled by Next.js route handler (not proxy)
      {
        source: '/api/claims/upload',
        destination: '/api/claims/upload',   // handled by route.ts — no rewrite
      },
      // All other API calls proxy to FastAPI
      { source: '/api/:path*', destination: 'http://localhost:8301/api/:path*' },
    ]
  },
}
module.exports = nextConfig
