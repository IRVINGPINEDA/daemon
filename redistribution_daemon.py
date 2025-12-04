#!/usr/bin/env python3
"""
Daemon de redistribución entre RIP y EIGRP
Se ejecuta en segundo plano continuamente
"""

import subprocess
import time
import sys
import os
import signal
import logging
from datetime import datetime

# Configuración de logging
LOG_FILE = "/var/log/redistribution.log"
PID_FILE = "/var/run/redistribution.pid"

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(LOG_FILE),
        logging.StreamHandler()
    ]
)

class RedistributionDaemon:
    def __init__(self, interval=10):
        self.interval = interval
        self.running = True
        
        # Redes conocidas (ajusta según tu topología)
        self.rip_networks = [
            "192.168.0.0/30",   # Router0-Router1
            "192.168.0.4/30",   # Router1-Router2
            "192.168.0.8/30",   # Router2-Router3
            "192.168.0.12/30",  # Router3-Router4
        ]
        
        self.eigrp_networks = [
            "192.168.0.24/30",  # Router6-Router7
            "192.168.0.28/30",  # Router7-Router8
            "192.168.0.32/30",  # Router6-Router9
            "192.168.0.36/30",  # Router9-Router10
        ]
        
        # Gateway de redistribución
        self.rip_gateway = "192.168.0.17"    # R5 lado RIP
        self.eigrp_gateway = "192.168.0.22"  # R5 lado EIGRP (ajusta según tu config)
    
    def signal_handler(self, signum, frame):
        """Maneja señales de terminación"""
        logging.info("Señal de terminación recibida. Deteniendo daemon...")
        self.running = False
        self.cleanup()
        sys.exit(0)
    
    def cleanup(self):
        """Limpieza al salir"""
        if os.path.exists(PID_FILE):
            os.remove(PID_FILE)
        logging.info("Daemon detenido")
    
    def write_pid(self):
        """Escribe el PID del proceso"""
        with open(PID_FILE, 'w') as f:
            f.write(str(os.getpid()))
    
    def add_route(self, network, gateway):
        """Agrega ruta estática"""
        try:
            cmd = f"vtysh -c 'configure terminal' -c 'ip route {network} {gateway}' -c 'end'"
            result = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=5)
            if result.returncode == 0:
                return True
            else:
                logging.warning(f"Error agregando ruta {network}: {result.stderr}")
                return False
        except Exception as e:
            logging.error(f"Excepción agregando ruta {network}: {e}")
            return False
    
    def check_route_exists(self, network):
        """Verifica si una ruta ya existe"""
        try:
            cmd = f"vtysh -c 'show ip route {network}'"
            result = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=5)
            return network in result.stdout
        except:
            return False
    
    def redistribute_rip_to_eigrp(self):
        """Redistribuye rutas RIP hacia zona EIGRP"""
        added = 0
        for network in self.rip_networks:
            if not self.check_route_exists(network):
                if self.add_route(network, self.eigrp_gateway):
                    logging.info(f"✓ RIP→EIGRP: {network} via {self.eigrp_gateway}")
                    added += 1
        return added
    
    def redistribute_eigrp_to_rip(self):
        """Redistribuye rutas EIGRP hacia zona RIP"""
        added = 0
        for network in self.eigrp_networks:
            if not self.check_route_exists(network):
                if self.add_route(network, self.rip_gateway):
                    logging.info(f"✓ EIGRP→RIP: {network} via {self.rip_gateway}")
                    added += 1
        return added
    
    def run(self):
        """Bucle principal del daemon"""
        logging.info("=" * 60)
        logging.info("Daemon de redistribución iniciado")
        logging.info(f"Intervalo: {self.interval} segundos")
        logging.info(f"PID: {os.getpid()}")
        logging.info("=" * 60)
        
        # Registra manejadores de señales
        signal.signal(signal.SIGTERM, self.signal_handler)
        signal.signal(signal.SIGINT, self.signal_handler)
        
        # Escribe PID
        self.write_pid()
        
        # Redistribución inicial
        logging.info("Redistribución inicial...")
        self.redistribute_rip_to_eigrp()
        self.redistribute_eigrp_to_rip()
        
        # Bucle de monitoreo
        cycle = 0
        while self.running:
            try:
                time.sleep(self.interval)
                cycle += 1
                
                logging.info(f"--- Ciclo {cycle} ---")
                rip_added = self.redistribute_rip_to_eigrp()
                eigrp_added = self.redistribute_eigrp_to_rip()
                
                if rip_added > 0 or eigrp_added > 0:
                    logging.info(f"Rutas agregadas: RIP→EIGRP={rip_added}, EIGRP→RIP={eigrp_added}")
                else:
                    logging.debug("Todas las rutas están presentes")
                    
            except Exception as e:
                logging.error(f"Error en el ciclo: {e}")
                time.sleep(5)
        
        self.cleanup()

def start_daemon():
    """Inicia el daemon"""
    if os.path.exists(PID_FILE):
        print("El daemon ya está en ejecución")
        print(f"   PID file: {PID_FILE}")
        sys.exit(1)
    
    # Verifica permisos root
    if os.geteuid() != 0:
        print("Este script debe ejecutarse como root")
        print("   Usa: python3 redistribution_daemon.py start")
        sys.exit(1)
    
    # Fork del proceso
    try:
        pid = os.fork()
        if pid > 0:
            # Proceso padre
            print(f"Daemon iniciado en segundo plano")
            print(f"   PID: {pid}")
            print(f"   Log: {LOG_FILE}")
            print(f"\nPara detener: python3 {sys.argv[0]} stop")
            print(f"Ver logs: tail -f {LOG_FILE}")
            sys.exit(0)
    except OSError as e:
        print(f"Error al hacer fork: {e}")
        sys.exit(1)
    
    # Proceso hijo (daemon)
    os.setsid()
    os.chdir('/')
    os.umask(0)
    
    # Redirige stdin, stdout, stderr
    sys.stdout.flush()
    sys.stderr.flush()
    
    with open('/dev/null', 'r') as f:
        os.dup2(f.fileno(), sys.stdin.fileno())
    with open('/dev/null', 'a+') as f:
        os.dup2(f.fileno(), sys.stdout.fileno())
    with open('/dev/null', 'a+') as f:
        os.dup2(f.fileno(), sys.stderr.fileno())
    
    # Inicia el daemon
    daemon = RedistributionDaemon(interval=10)
    daemon.run()

def stop_daemon():
    """Detiene el daemon"""
    if not os.path.exists(PID_FILE):
        print("El daemon no está en ejecución")
        sys.exit(1)
    
    with open(PID_FILE, 'r') as f:
        pid = int(f.read().strip())
    
    try:
        os.kill(pid, signal.SIGTERM)
        print(f"Daemon detenido (PID: {pid})")
        time.sleep(1)
        if os.path.exists(PID_FILE):
            os.remove(PID_FILE)
    except ProcessLookupError:
        print(f"Proceso {pid} no encontrado")
        os.remove(PID_FILE)
    except Exception as e:
        print(f"Error deteniendo daemon: {e}")

def status_daemon():
    """Muestra el estado del daemon"""
    if not os.path.exists(PID_FILE):
        print("Daemon: DETENIDO")
        return
    
    with open(PID_FILE, 'r') as f:
        pid = int(f.read().strip())
    
    try:
        os.kill(pid, 0)  # Verifica si el proceso existe
        print(f"Daemon: EN EJECUCIÓN")
        print(f"   PID: {pid}")
        print(f"   Log: {LOG_FILE}")
        print(f"\nÚltimas líneas del log:")
        subprocess.run(f"tail -n 10 {LOG_FILE}", shell=True)
    except ProcessLookupError:
        print(f" Daemon: DETENIDO (PID file huérfano)")
        os.remove(PID_FILE)

def main():
    if len(sys.argv) < 2:
        print("Uso:")
        print(f"  python3 {sys.argv[0]} start   # Inicia el daemon")
        print(f"  python3 {sys.argv[0]} stop    # Detiene el daemon")
        print(f"  python3 {sys.argv[0]} status  # Estado del daemon")
        print(f"  python3 {sys.argv[0]} restart # Reinicia el daemon")
        sys.exit(1)
    
    command = sys.argv[1].lower()
    
    if command == "start":
        start_daemon()
    elif command == "stop":
        stop_daemon()
    elif command == "status":
        status_daemon()
    elif command == "restart":
        stop_daemon()
        time.sleep(2)
        start_daemon()
    else:
        print(f" Comando desconocido: {command}")
        sys.exit(1)

if __name__ == "__main__":
    main()
