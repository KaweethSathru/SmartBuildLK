import { defineConfig, loadEnv } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '');
  const apiTarget = env.VITE_API_BASE_URL || 'http://127.0.0.1:8000';

  return {
    plugins: [react(), tailwindcss()],
    build: {
      rollupOptions: {
        output: {
          manualChunks(id) {
            if (!id.includes('node_modules')) return undefined;
            if (
              /[\\/]node_modules[\\/](react|react-dom|scheduler)[\\/]/.test(id)
            ) {
              return 'vendor-react';
            }
            if (/[\\/]node_modules[\\/](d3-[^\\/]+|internmap)[\\/]/.test(id)) {
              return 'vendor-d3';
            }
            if (
              /[\\/]node_modules[\\/](recharts|victory-vendor|decimal\.js|clsx|eventemitter3|react-is)[\\/]/.test(
                id,
              )
            ) {
              return 'vendor-recharts';
            }
            return undefined;
          },
        },
      },
    },
    server: {
      port: 5173,
      strictPort: true,
      proxy: {
        '/api': {
          target: apiTarget,
          changeOrigin: true,
        },
        '/assets': {
          target: apiTarget,
          changeOrigin: true,
        },
      },
    },
  };
});
