# MIRPR 2026-2027 | Team 36

## Project 13 - LLM Security Guardian: OWASP Top 10 for LLM Applications Checker

**Project owner**: Laura Cernău  
**Team members**: Chirilă Beatrice, Cioată Ariana, Buzincu Emanuel  

---

### Problema
Odată cu adoptarea masivă a aplicațiilor bazate pe LLM-uri, securitatea acestora a devenit o prioritate critică. Acest proiect propune un utilitar de tip DevSecOps capabil să scaneze codul sursă și să identifice vulnerabilități din standardul OWASP Top 10 for LLM Applications (ex. Prompt Injection, System Prompt Leakage). Instrumentele clasice de analiză statică eșuează adesea în înțelegerea contextului semantic al integrărilor AI, lăsând breșe periculoase de securitate.

### Soluția propusă
Sistemul acționează ca un punct de control automatizat direct în pipeline-ul CI/CD. Analizează semantica codului folosind Transfer Learning și un model de clasificare ML antrenat local, blocând codul vulnerabil înainte să ajungă în producție și oferind explicații pentru decizia luată.

### Arhitectura
<p align="center">
  <img width="800" alt="Arhitectura LLM Security Guardian" src="https://github.com/user-attachments/assets/9425d69a-8f01-4b18-9d5e-7be7a95cd92b" />
</p>
