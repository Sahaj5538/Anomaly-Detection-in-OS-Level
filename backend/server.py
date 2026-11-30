import psutil
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
import random
from sklearn.ensemble import IsolationForest
import numpy as np

app = FastAPI()

# Enable CORS for the frontend to communicate with the backend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Allows all origins
    allow_credentials=True,
    allow_methods=["*"],  # Allows all methods
    allow_headers=["*"],  # Allows all headers
)

WHITELIST = ["chrome.exe", "explorer.exe", "svchost.exe", "Code.exe", "System"]

@app.get("/data")
def get_telemetry():
    processes = []
    
    # Grab live processes from the OS
    for proc in psutil.process_iter(['pid', 'name', 'cpu_percent', 'memory_info', 'num_threads']):
        try:
            processes.append(proc.info)
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            pass
            
    # Sort processes by CPU usage to highlight the active ones
    processes.sort(key=lambda x: x.get('cpu_percent', 0) or 0, reverse=True)
    real_processes = processes[:25]
    
    # Inject our fake dummy malware
    dummy_malware = {
        'name': 'dummy_malware.exe',
        'pid': 99999,
        'cpu_percent': random.uniform(95.0, 100.0),
        'memory_info': type('obj', (object,), {'rss': 2500 * 1024 * 1024})(),
        'num_threads': random.randint(150, 250)
    }
    
    final_procs = real_processes + [dummy_malware]
    
    # Prepare features for Isolation Forest
    X = []
    for p in final_procs:
        cpu = p.get('cpu_percent', 0) or 0
        mem = (p.get('memory_info').rss / (1024 * 1024)) if p.get('memory_info') else 0
        threads = p.get('num_threads', 1) or 1
        X.append([cpu, mem, threads])
        
    X_np = np.array(X)
    
    # Train Isolation Forest on the fly
    model = IsolationForest(contamination=0.05, random_state=42)
    model.fit(X_np)
    
    data = []
    for p in final_procs:
        name = p.get('name', 'Unknown')
        cpu = p.get('cpu_percent', 0) or 0
        mem_mb = (p.get('memory_info').rss / (1024 * 1024)) if p.get('memory_info') else 0
        
        is_malware = name == 'dummy_malware.exe'
        
        # Determine strict simulation requirements
        if is_malware:
            anomaly_score = random.uniform(0.92, 0.99)
            status = "HIGH RISK ANOMALY"
            risk = "High"
            action = "Terminate Process"
            reason = "Malware pattern detected"
            xai_explanation = {
                "CPU usage": {"impact": "high", "contribution": random.randint(75, 90)},
                "Process creation rate": {"impact": "high", "contribution": random.randint(60, 80)},
                "Unknown process name": {"impact": "moderate", "contribution": random.randint(30, 50)}
            }
        else:
            anomaly_score = random.uniform(0.10, 0.30)
            status = "NORMAL"
            risk = "Low"
            action = "No action needed"
            reason = "Trusted process behavior"
            xai_explanation = None
            
            if name not in WHITELIST and (cpu > 15 or mem_mb > 500):
                risk = "Medium"
                reason = "Elevated resource usage detected."
                action = "Monitor this process"
                
        data.append({
            "system_id": "Local-Node",
            "process": name,
            "pid": p.get('pid'),
            "cpu": round(float(cpu), 1),
            "memory": int(mem_mb),
            "anomaly_score": round(anomaly_score, 2),
            "status": status,
            "risk_level": risk,
            "reason": reason,
            "recommended_action": action,
            "confidence": random.randint(80, 99) if risk != "Low" else None,
            "xai_explanation": xai_explanation
        })
        
    return data

if __name__ == "__main__":
    import uvicorn
    # Starts server on http://127.0.0.1:8000
    uvicorn.run(app, host="127.0.0.1", port=8000)
