# Java 第一章补充讲义：JDK、环境变量与终端编译命令速查

## 1. JDK、JRE 与 JVM 的分工
- **JVM（Java Virtual Machine，Java 虚拟机）**：负责执行编译后的 `.class` 字节码文件，是实现「一次编译，到处运行」的核心。
- **JRE（Java Runtime Environment，Java 运行时环境）**：包含 JVM 和运行 Java 程序所需的核心类库。**只装 JRE 只能运行 `.class`，没有 `javac` 编译器**。
- **JDK（Java Development Kit，Java 开发工具包）**：包含 JRE + 开发工具（`javac` 编译器、`java` 启动器、`jar` 等）。写 Java 代码必须安装 JDK。

## 2. 环境变量：`JAVA_HOME` 与 `PATH`
- **`JAVA_HOME`**：指向 JDK 安装根目录（例如 `C:\Program Files\Java\jdk-17` 或 macOS `/Library/Java/JavaVirtualMachines/jdk-17.jdk/Contents/Home`）。
- **`PATH`**：把 `%JAVA_HOME%\bin`（Windows）或 `$JAVA_HOME/bin`（macOS/Linux）加入 `PATH` 后，终端才能在任意目录直接识别 `javac` 与 `java` 命令。
- **常见排查**：出现 `javac: command not found` 或 `'javac' 不是内部或外部命令` 时，先检查 `JAVA_HOME` 是否指向 JDK 根目录（不能多写 `\bin`）、`PATH` 是否包含 `bin` 目录，修改后需**重启终端**生效。

## 3. 基础编译与运行命令（单文件入门）
1. 源文件名必须与 `public class` 类名**完全一致（区分大小写）**，例如 `public class HelloStudy` 必须保存在 `HelloStudy.java` 中。
2. 编译：`javac HelloStudy.java` —— 生成同目录的 `HelloStudy.class`。
3. 运行：`java HelloStudy` —— 注意**不要带 `.class` 后缀**。

## 4. 进阶终端参数补充（`javac -d` 与 `java -cp`，选学扩展）
在多目录工程或手写包结构（`package demo;`）时，常见命令如下：
- **`javac -d out src/demo/Hello.java`**：`-d out` 表示将生成的 `.class` 文件按包路径输出到 `out/` 目录，生成 `out/demo/Hello.class`。
- **`java -cp out demo.Hello`**：`-cp`（`-classpath`）告诉 JVM 去 `out/` 目录下查找类，并传入完整类名 `demo.Hello` 启动。
- **注意**：`CLASSPATH` / `-cp` 指向的是**编译后的 `.class` 根目录（如 `out`）**，不是 `.java` 源码目录；如果报错 `ClassNotFoundException` 或 `找不到或无法加载主类`，优先检查 `-cp` 路径与包名是否匹配。

## 5. 编译期错误 vs 运行期错误
- **编译期错误（`javac` 阶段拦截）**：语法错误、关键字误作变量名（如 `String class = "a";`）、缺少分号、未闭合注释 `/* ...`、文件名与 `public class` 不一致。
- **运行期错误（`java` 阶段抛出）**：`ClassNotFoundException`（找不到类）、`NoSuchMethodError: main`（缺少标准 `public static void main(String[] args)`）、`UnsupportedClassVersionError`（高版本 JDK 编译的 `.class` 在低版本 JRE/JVM 上运行）。
