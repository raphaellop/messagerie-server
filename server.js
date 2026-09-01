const http = require("http");
const WebSocket = require("ws");

const PORT = process.env.PORT || 10000;

const server = http.createServer((req, res) => {
    res.writeHead(200, {
        "Content-Type": "text/plain; charset=utf-8"
    });

    res.end("Serveur de messagerie fonctionne !");
});

const wss = new WebSocket.Server({
    server: server
});

wss.on("connection", (socket) => {

    console.log("Nouvelle connexion");

    socket.send("Bienvenue sur la messagerie !");

    socket.on("message", (message) => {

        const text = message.toString().trim();

        if (!text) {
            return;
        }

        console.log("Message reçu :", text);

        // Envoyer le message à tous les autres utilisateurs
        wss.clients.forEach((client) => {

            if (
                client !== socket &&
                client.readyState === WebSocket.OPEN
            ) {
                client.send(text);
            }

        });
    });

    socket.on("close", () => {
        console.log("Connexion fermée");
    });

    socket.on("error", (error) => {
        console.log("Erreur :", error.message);
    });
});

server.listen(PORT, "0.0.0.0", () => {
    console.log(
        `Serveur démarré sur le port ${PORT}`
    );
});
