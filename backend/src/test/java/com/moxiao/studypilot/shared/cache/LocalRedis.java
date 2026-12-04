package com.moxiao.studypilot.shared.cache;

import java.io.IOException;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Arrays;
import java.util.concurrent.TimeUnit;

public final class LocalRedis implements AutoCloseable {
    private final int port;
    private final Process process;

    public static boolean available() {
        return Arrays.stream(System.getenv().getOrDefault("PATH", "").split(java.io.File.pathSeparator))
                .filter(path -> !path.isBlank()).map(path -> Path.of(path, "redis-server")).anyMatch(Files::isExecutable);
    }

    public LocalRedis() throws IOException, InterruptedException {
        try (var socket = new ServerSocket(0, 1, InetAddress.getLoopbackAddress())) {
            port = socket.getLocalPort();
        }
        process = new ProcessBuilder("redis-server", "--bind", "127.0.0.1", "--port", Integer.toString(port),
                "--save", "", "--appendonly", "no").redirectErrorStream(true)
                .redirectOutput(ProcessBuilder.Redirect.DISCARD).start();
        boolean ready = false;
        try {
            for (int attempt = 0; attempt < 100 && process.isAlive(); attempt++) {
                try (Socket socket = new Socket()) {
                    socket.connect(new InetSocketAddress("127.0.0.1", port), 100);
                    ready = true;
                    return;
                } catch (IOException notReady) {
                    Thread.sleep(25);
                }
            }
            throw new IOException("Temporary Redis did not listen on its allocated port");
        } finally {
            if (!ready) {
                close();
            }
        }
    }

    public int port() {
        return port;
    }

    @Override
    public void close() throws InterruptedException {
        process.destroy();
        if (!process.waitFor(2, TimeUnit.SECONDS)) {
            process.destroyForcibly();
            process.waitFor(2, TimeUnit.SECONDS);
        }
    }
}
