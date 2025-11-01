import multiprocessing as mp
import matplotlib.pyplot as plt
import time

def affichage(pipe):
    """Processus indépendant pour l'affichage"""
    plt.ion()
    fig, ax = plt.subplots()
    line, = ax.plot([], [])
    ax.set_xlabel("Temps")
    ax.set_ylabel("Valeur")

    data = []
    running = True

    while running:
        # Vérifie si le processus principal a envoyé des données
        while pipe.poll():
            msg = pipe.recv()
            if msg == "STOP":
                running = False
                break
            data.append(msg)

        if data:
            xs, ys = zip(*data)
            line.set_data(xs, ys)
            ax.relim()
            ax.autoscale_view()
            plt.draw()
            plt.pause(0.01)

        time.sleep(0.1)  # évite de saturer le CPU

    plt.close(fig)
    print("Processus graphique terminé.")

def acquisition(pipe):
    """Programme principal simulé"""
    t = 0
    try:
        while t < 60:  # 60 s d'acquisition
            pipe.send((t, t ** 0.5))
            t += 5
            time.sleep(1)
    except KeyboardInterrupt:
        print("Arrêt demandé.")
    finally:
        pipe.send("STOP")

if __name__ == "__main__":
    parent_conn, child_conn = mp.Pipe()

    p = mp.Process(target=affichage, args=(child_conn,))
    p.start()

    acquisition(parent_conn)

    p.join()
    print("Programme principal terminé.")

