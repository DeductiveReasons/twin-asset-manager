import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// npm run dev talks to the asset manager (python manage.py serve) on port 8795.
const server = 'http://127.0.0.1:8795';
export default defineConfig({
  plugins: [react()],
  build: { assetsDir: 'static' },  // /assets/ is where the images are served from
  server: { port: 5175, proxy: { '/api': server, '/assets': server, '/p': server, '/local-upload': server } },
});
