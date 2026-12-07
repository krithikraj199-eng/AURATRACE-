import { createHash } from "node:crypto";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { network } from "hardhat";

async function main() {
  const connection = await network.connect();
  const { ethers } = connection;

  const [deployer] = await ethers.getSigners();
  const netInfo = await ethers.provider.getNetwork();

  console.log(`Deploying AuraTraceRegistry from ${deployer.address} on chainId=${netInfo.chainId}...`);

  const registry = await ethers.deployContract("AuraTraceRegistry");
  await registry.waitForDeployment();

  const contractAddress = await registry.getAddress();
  const deployTx = registry.deploymentTransaction();
  if (!deployTx) {
    throw new Error("Missing deployment transaction.");
  }
  const receipt = await deployTx.wait();
  if (!receipt || receipt.status !== 1) {
    throw new Error(`Deployment receipt failed (status=${receipt?.status ?? "null"}).`);
  }

  const bytecode = await ethers.provider.getCode(contractAddress);
  if (!bytecode || bytecode === "0x") {
    throw new Error(`No bytecode found at deployed address ${contractAddress}.`);
  }
  const runtimeBytecodeHash = createHash("sha256")
    .update(Buffer.from(bytecode.slice(2), "hex"))
    .digest("hex");

  const artifactPath = path.resolve(
    "artifacts",
    "contracts",
    "AuraTraceRegistry.sol",
    "AuraTraceRegistry.json",
  );
  const artifact = JSON.parse(readFileSync(artifactPath, "utf8"));

  const abiDir = path.resolve("..", "app", "contracts");
  mkdirSync(abiDir, { recursive: true });
  const abiOutPath = path.join(abiDir, "AuraTraceRegistry.abi.json");
  writeFileSync(abiOutPath, JSON.stringify(artifact.abi, null, 2), "utf8");

  const deploymentMeta = {
    contractName: "AuraTraceRegistry",
    network: connection.networkName,
    chainId: Number(netInfo.chainId),
    contractAddress,
    deployerAddress: deployer.address,
    deploymentTxHash: deployTx.hash,
    blockNumber: receipt.blockNumber,
    deploymentBlockHash: receipt.blockHash,
    receiptStatus: receipt.status,
    bytecodeBytes: (bytecode.length - 2) / 2,
    runtimeBytecodeHash,
    artifactPath: "blockchain/artifacts/contracts/AuraTraceRegistry.sol/AuraTraceRegistry.json",
    abiPath: "app/contracts/AuraTraceRegistry.abi.json",
  };

  const deploymentOutPath = path.join(abiDir, "deployment.json");
  writeFileSync(deploymentOutPath, JSON.stringify(deploymentMeta, null, 2), "utf8");

  console.log("DEPLOYMENT_RESULT=" + JSON.stringify(deploymentMeta));
}

main().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
