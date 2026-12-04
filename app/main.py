from fastapi import FastAPI

app = FastAPI(title="IconsTrail")


@app.get("/")
def home():
    return {"message": "Welcome to IconsTrail"}




@app.get("/health")
def health():
    return {"status": "ok"}