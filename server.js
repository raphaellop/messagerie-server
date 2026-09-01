const http = require("http");
const WebSocket = require("ws");

const PORT = process.env.PORT || 10000;

const server = http.createServer((req, res) => {
    res.writeHead(200, {
        "Content-Type": "text/plain"
    });

    res.end("Serveur de messagerie fonctionne !");
});

const wss = new WebSocket.Server({
    server: server
});

wss.on("connection", (socket) => {

    console.log("Nouvelle connexion");

    socket.send(
        "Bienvenue sur la messagerie !"
    );

    socket.on("message", (message) => {

        const text = message.toString();

        console.log("Message reçu :", text);

        // Envoyer le message à tous les utilisateurs connectés
        wss.clients.forEach((client) => {

            if (client.readyState === WebSocket.OPEN) {
                client.send(text);
            }

        });
    });

    socket.on("close", () => {
        console.log("Connexion fermée");
    });

    socket.on("error", (error) => {
        console.log("Erreur :", error);
    });
});

server.listen(PORT, () => {
    console.log(
        `Serveur démarré sur le port ${PORT}`
    );
});
