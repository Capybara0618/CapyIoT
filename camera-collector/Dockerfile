FROM maven:3.9.12-eclipse-temurin-21 AS build
WORKDIR /workspace
COPY backend/pom.xml backend/pom.xml
COPY camera-collector/ camera-collector/
RUN --mount=type=cache,target=/root/.m2 mvn -B -ntp -f camera-collector/pom.xml -DskipTests package

FROM eclipse-temurin:21-jre-alpine
RUN addgroup -S capyiot && adduser -S capyiot -G capyiot
WORKDIR /app
COPY --from=build /workspace/camera-collector/target/camera-collector-0.1.0-SNAPSHOT.jar app.jar
USER capyiot
ENTRYPOINT ["java", "-jar", "app.jar"]
CMD ["/config/config.json"]
