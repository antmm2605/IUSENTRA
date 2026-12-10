import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins:[react()],
  define:{ "process.env.NODE_ENV": JSON.stringify("production") },
  build:{
    emptyOutDir:true,
    outDir:'../lex-voice-uat-dist',
    lib:{entry:'src/features/lex/voicePilotTestEntry.tsx',formats:['es'],fileName:()=>'lex-voice-uat.js'},
  },
})
