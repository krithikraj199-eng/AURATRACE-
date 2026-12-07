import { expect } from "chai";
import { createHash } from "node:crypto";
import { network } from "hardhat";

const { ethers } = await network.create();

function sha256Bytes32(payload: string): string {
  return "0x" + createHash("sha256").update(payload, "utf8").digest("hex");
}

const Role = {
  None: 0n,
  Administrator: 1n,
  FarmerCollector: 2n,
  Transporter: 3n,
  Processor: 4n,
  QualityInspector: 5n,
  Manufacturer: 6n,
} as const;

const BatchStatus = {
  Collected: 0n,
  InTransit: 1n,
  Processing: 2n,
  QualityInspected: 3n,
  Manufactured: 4n,
} as const;

const QualityState = {
  Pending: 0n,
  Approved: 1n,
  Rejected: 2n,
} as const;

describe("AuraTraceRegistry", function () {
  async function deployWithActorsFixture() {
    const [
      admin,
      farmer,
      transporter,
      processor,
      inspector,
      manufacturer,
      stranger,
      secondFarmer,
    ] = await ethers.getSigners();

    const registry = await ethers.deployContract("AuraTraceRegistry");
    await registry.waitForDeployment();

    await registry.connect(admin).registerAccount(farmer.address, Role.FarmerCollector);
    await registry.connect(admin).registerAccount(transporter.address, Role.Transporter);
    await registry.connect(admin).registerAccount(processor.address, Role.Processor);
    await registry.connect(admin).registerAccount(inspector.address, Role.QualityInspector);
    await registry.connect(admin).registerAccount(manufacturer.address, Role.Manufacturer);

    return {
      registry,
      admin,
      farmer,
      transporter,
      processor,
      inspector,
      manufacturer,
      stranger,
      secondFarmer,
    };
  }

  it("1. Should deploy cleanly with deployer as primary Administrator", async function () {
    const [admin] = await ethers.getSigners();
    const registry = await ethers.deployContract("AuraTraceRegistry");
    await registry.waitForDeployment();

    expect(await registry.admin()).to.equal(admin.address);
    const [role, authorized] = await registry.getAccountRole(admin.address);
    expect(role).to.equal(Role.Administrator);
    expect(authorized).to.equal(true);
    expect(await registry.getTotalCounts()).to.deep.equal([0n, 0n, 0n]);
  });

  it("2. Should allow admin to register authorized supply-chain accounts", async function () {
    const { registry, admin, farmer, manufacturer } = await deployWithActorsFixture();

    const [farmerRole, farmerAuth] = await registry.getAccountRole(farmer.address);
    expect(farmerRole).to.equal(Role.FarmerCollector);
    expect(farmerAuth).to.equal(true);

    await expect(
      registry.connect(admin).registerAccount(manufacturer.address, Role.Manufacturer),
    ).to.emit(registry, "AccountAuthorizationUpdated");
  });

  it("3. Should reject unauthorized user registration and unauthorized operations", async function () {
    const { registry, stranger, secondFarmer } = await deployWithActorsFixture();
    const h = sha256Bytes32("unauth-test");

    await expect(
      registry.connect(stranger).registerAccount(secondFarmer.address, Role.FarmerCollector),
    ).to.be.revertedWithCustomError(registry, "UnauthorizedAdmin");

    await expect(
      registry.connect(stranger).registerHerbBatch("B-UNAUTH", "EV-UNAUTH", "ASHWA", h),
    ).to.be.revertedWithCustomError(registry, "UnauthorizedAccount");
  });

  it("4. Should register a herb batch with SHA-256 hash and emit events", async function () {
    const { registry, farmer } = await deployWithActorsFixture();
    const dataHash = sha256Bytes32("AURA-B001|Withania somnifera|2026-12-05T10:00:00Z");

    await expect(
      registry.connect(farmer).registerHerbBatch("AURA-B001", "EV-001", "ASHWAGANDHA", dataHash),
    )
      .to.emit(registry, "HerbBatchRegistered")
      .and.to.emit(registry, "RecordHashAnchored");

    const batch = await registry.getBatch("AURA-B001");
    expect(batch.id).to.equal("AURA-B001");
    expect(batch.herbCode).to.equal("ASHWAGANDHA");
    expect(batch.collector).to.equal(farmer.address);
    expect(batch.currentCustodian).to.equal(farmer.address);
    expect(batch.status).to.equal(BatchStatus.Collected);
    expect(batch.qualityState).to.equal(QualityState.Pending);
    expect(batch.initialHash).to.equal(dataHash);
    expect(batch.latestHash).to.equal(dataHash);
  });

  it("5. Should reject duplicate herb batch IDs", async function () {
    const { registry, farmer } = await deployWithActorsFixture();
    const h1 = sha256Bytes32("batch-1");
    const h2 = sha256Bytes32("batch-1-dup");

    await registry.connect(farmer).registerHerbBatch("AURA-B001", "EV-001", "ASHWA", h1);

    await expect(
      registry.connect(farmer).registerHerbBatch("AURA-B001", "EV-002", "ASHWA", h2),
    )
      .to.be.revertedWithCustomError(registry, "DuplicateBatch")
      .withArgs("AURA-B001");
  });

  it("6. Should reject duplicate event identifiers", async function () {
    const { registry, farmer, transporter } = await deployWithActorsFixture();
    const h1 = sha256Bytes32("ev-1");
    const h2 = sha256Bytes32("ev-2");

    await registry.connect(farmer).registerHerbBatch("AURA-B001", "EV-DUP", "ASHWA", h1);

    await expect(
      registry.connect(farmer).recordCustodyTransfer("AURA-B001", "EV-DUP", transporter.address, h2, "Dispatch"),
    )
      .to.be.revertedWithCustomError(registry, "DuplicateEvent")
      .withArgs("EV-DUP");
  });

  it("7. Should reject operations on unregistered or invalid batch IDs", async function () {
    const { registry, farmer, transporter, inspector } = await deployWithActorsFixture();
    const h = sha256Bytes32("missing");

    await expect(
      registry.connect(farmer).recordCustodyTransfer("UNKNOWN-BATCH", "EV-X1", transporter.address, h, "Note"),
    ).to.be.revertedWithCustomError(registry, "BatchNotFound");

    await expect(
      registry.connect(inspector).recordQualityInspection("UNKNOWN-BATCH", "EV-X2", true, h, "Pass"),
    ).to.be.revertedWithCustomError(registry, "BatchNotFound");

    await expect(
      registry.connect(farmer).registerHerbBatch("", "EV-X3", "ASHWA", h),
    ).to.be.revertedWithCustomError(registry, "EmptyIdentifier");

    await expect(
      registry.connect(farmer).registerHerbBatch("AURA-ZERO", "EV-X4", "ASHWA", ethers.ZeroHash),
    ).to.be.revertedWithCustomError(registry, "InvalidHash");
  });

  it("8. Should record valid custody transfers across authorized stakeholders", async function () {
    const { registry, farmer, transporter, processor } = await deployWithActorsFixture();
    const h1 = sha256Bytes32("collect");
    const h2 = sha256Bytes32("handover-1");
    const h3 = sha256Bytes32("handover-2");

    await registry.connect(farmer).registerHerbBatch("AURA-B002", "EV-101", "TULSI", h1);

    await expect(
      registry.connect(farmer).recordCustodyTransfer("AURA-B002", "EV-102", transporter.address, h2, "To truck"),
    ).to.emit(registry, "CustodyTransferred");

    let batch = await registry.getBatch("AURA-B002");
    expect(batch.currentCustodian).to.equal(transporter.address);
    expect(batch.status).to.equal(BatchStatus.InTransit);

    await registry.connect(transporter).recordCustodyTransfer("AURA-B002", "EV-103", processor.address, h3, "Arrived");
    batch = await registry.getBatch("AURA-B002");
    expect(batch.currentCustodian).to.equal(processor.address);
  });

  it("9. Should reject unauthorized or invalid custody transfers", async function () {
    const { registry, farmer, transporter, stranger } = await deployWithActorsFixture();
    const h = sha256Bytes32("custody-err");

    await registry.connect(farmer).registerHerbBatch("AURA-B003", "EV-201", "BRAHMI", h);

    // Non-custodian cannot transfer
    await expect(
      registry.connect(transporter).recordCustodyTransfer("AURA-B003", "EV-202", transporter.address, h, "Steal"),
    ).to.be.revertedWithCustomError(registry, "UnauthorizedCustodian");

    // Cannot transfer to unauthorized stranger or self
    await expect(
      registry.connect(farmer).recordCustodyTransfer("AURA-B003", "EV-203", stranger.address, h, "Bad target"),
    ).to.be.revertedWithCustomError(registry, "InvalidCustodyRecipient");

    await expect(
      registry.connect(farmer).recordCustodyTransfer("AURA-B003", "EV-204", farmer.address, h, "Self"),
    ).to.be.revertedWithCustomError(registry, "InvalidCustodyRecipient");
  });

  it("10. Should allow custodian processor to record processing events", async function () {
    const { registry, farmer, processor } = await deployWithActorsFixture();
    const h1 = sha256Bytes32("b4-collect");
    const h2 = sha256Bytes32("b4-transfer");
    const h3 = sha256Bytes32("b4-dry");

    await registry.connect(farmer).registerHerbBatch("AURA-B004", "EV-301", "NEEM", h1);
    // Processor cannot process before holding custody
    await expect(
      registry.connect(processor).recordProcessing("AURA-B004", "EV-301B", "DRYING", h3, "Early"),
    ).to.be.revertedWithCustomError(registry, "UnauthorizedCustodian");

    await registry.connect(farmer).recordCustodyTransfer("AURA-B004", "EV-302", processor.address, h2, "To plant");
    await expect(
      registry.connect(processor).recordProcessing("AURA-B004", "EV-303", "DRYING", h3, "Shade dried"),
    ).to.emit(registry, "ProcessingRecorded");

    const batch = await registry.getBatch("AURA-B004");
    expect(batch.status).to.equal(BatchStatus.Processing);
  });

  it("11. Should record quality inspection approval", async function () {
    const { registry, farmer, inspector } = await deployWithActorsFixture();
    await registry.connect(farmer).registerHerbBatch("AURA-B005", "EV-401", "AMLA", sha256Bytes32("c5"));

    await expect(
      registry.connect(inspector).recordQualityInspection("AURA-B005", "EV-402", true, sha256Bytes32("qa5"), "Purity OK"),
    )
      .to.emit(registry, "QualityInspected")
      .withArgs("AURA-B005", "AURA-B005", "EV-402", inspector.address, true, sha256Bytes32("qa5"), (ts: bigint) => ts > 0n);

    const batch = await registry.getBatch("AURA-B005");
    expect(batch.qualityState).to.equal(QualityState.Approved);
    expect(batch.status).to.equal(BatchStatus.QualityInspected);
  });

  it("12. Should record quality inspection rejection and block further processing", async function () {
    const { registry, farmer, processor, inspector } = await deployWithActorsFixture();
    await registry.connect(farmer).registerHerbBatch("AURA-B006", "EV-501", "SHATAVARI", sha256Bytes32("c6"));
    await registry.connect(farmer).recordCustodyTransfer("AURA-B006", "EV-502", processor.address, sha256Bytes32("t6"), "Sent");

    await registry.connect(inspector).recordQualityInspection("AURA-B006", "EV-503", false, sha256Bytes32("qa6-fail"), "Heavy metals exceeded");
    const batch = await registry.getBatch("AURA-B006");
    expect(batch.qualityState).to.equal(QualityState.Rejected);

    await expect(
      registry.connect(processor).recordProcessing("AURA-B006", "EV-504", "POWDERING", sha256Bytes32("p6"), "Should block"),
    ).to.be.revertedWithCustomError(registry, "BatchRejectedForProcessing");
  });

  it("13. Should allow manufacturing with quality-approved herb batches held by manufacturer", async function () {
    const { registry, farmer, inspector, manufacturer } = await deployWithActorsFixture();
    await registry.connect(farmer).registerHerbBatch("AURA-B007", "EV-601", "ASHWA", sha256Bytes32("c7"));
    await registry.connect(inspector).recordQualityInspection("AURA-B007", "EV-602", true, sha256Bytes32("qa7"), "Passed");
    await registry.connect(farmer).recordCustodyTransfer("AURA-B007", "EV-602B", manufacturer.address, sha256Bytes32("tr7"), "Ship to manufacturer");

    const prodHash = sha256Bytes32("PROD-001|AURA-B007");
    await expect(
      registry.connect(manufacturer).registerProduct("PROD-001", "EV-603", ["AURA-B007"], prodHash),
    )
      .to.emit(registry, "ProductRegistered")
      .and.to.emit(registry, "BatchAllocatedToProduct");

    const batch = await registry.getBatch("AURA-B007");
    expect(batch.status).to.equal(BatchStatus.Manufactured);
    expect(await registry.getBatchProductIds("AURA-B007")).to.deep.equal(["PROD-001"]);
  });

  it("14. Should prevent manufacturing with rejected or uninspected herb batches", async function () {
    const { registry, farmer, inspector, manufacturer } = await deployWithActorsFixture();
    await registry.connect(farmer).registerHerbBatch("AURA-B008", "EV-701", "TULSI", sha256Bytes32("c8"));
    await registry.connect(farmer).recordCustodyTransfer("AURA-B008", "EV-701B", manufacturer.address, sha256Bytes32("tr8"), "Transfer");
    await registry.connect(farmer).registerHerbBatch("AURA-B009", "EV-702", "BRAHMI", sha256Bytes32("c9"));
    await registry.connect(inspector).recordQualityInspection("AURA-B009", "EV-703", false, sha256Bytes32("qa9-fail"), "Failed");
    await registry.connect(farmer).recordCustodyTransfer("AURA-B009", "EV-703B", manufacturer.address, sha256Bytes32("tr9"), "Quarantine transfer");

    await expect(
      registry.connect(manufacturer).registerProduct("PROD-PEND", "EV-704", ["AURA-B008"], sha256Bytes32("pp")),
    )
      .to.be.revertedWithCustomError(registry, "BatchNotQualityApproved")
      .withArgs("AURA-B008");

    await expect(
      registry.connect(manufacturer).registerProduct("PROD-REJ", "EV-705", ["AURA-B009"], sha256Bytes32("pr")),
    )
      .to.be.revertedWithCustomError(registry, "BatchNotQualityApproved")
      .withArgs("AURA-B009");
  });

  it("15. Should support multi-herb product registration and reject duplicate batch in same product", async function () {
    const { registry, farmer, inspector, manufacturer } = await deployWithActorsFixture();
    await registry.connect(farmer).registerHerbBatch("AURA-M1", "EV-801", "ASHWA", sha256Bytes32("m1"));
    await registry.connect(farmer).registerHerbBatch("AURA-M2", "EV-802", "TULSI", sha256Bytes32("m2"));
    await registry.connect(inspector).recordQualityInspection("AURA-M1", "EV-803", true, sha256Bytes32("qa-m1"), "OK");
    await registry.connect(inspector).recordQualityInspection("AURA-M2", "EV-804", true, sha256Bytes32("qa-m2"), "OK");
    await registry.connect(farmer).recordCustodyTransfer("AURA-M1", "EV-804A", manufacturer.address, sha256Bytes32("tr-m1"), "Ship");
    await registry.connect(farmer).recordCustodyTransfer("AURA-M2", "EV-804B", manufacturer.address, sha256Bytes32("tr-m2"), "Ship");

    await expect(
      registry.connect(manufacturer).registerProduct("PROD-DUP-B", "EV-805", ["AURA-M1", "AURA-M1"], sha256Bytes32("dup")),
    ).to.be.revertedWithCustomError(registry, "DuplicateSourceBatchInProduct");

    const multiHash = sha256Bytes32("PROD-MULTI|AURA-M1,AURA-M2");
    await registry.connect(manufacturer).registerProduct("PROD-MULTI", "EV-806", ["AURA-M1", "AURA-M2"], multiHash);

    const product = await registry.getProduct("PROD-MULTI");
    expect(product.id).to.equal("PROD-MULTI");
    expect(product.manufacturer).to.equal(manufacturer.address);
    expect(product.sourceBatchIds).to.deep.equal(["AURA-M1", "AURA-M2"]);
    expect(product.dataHash).to.equal(multiHash);
  });

  it("16. Should reject duplicate product IDs", async function () {
    const { registry, farmer, inspector, manufacturer } = await deployWithActorsFixture();
    await registry.connect(farmer).registerHerbBatch("AURA-P1", "EV-901", "ASHWA", sha256Bytes32("p1"));
    await registry.connect(inspector).recordQualityInspection("AURA-P1", "EV-902", true, sha256Bytes32("qap1"), "OK");
    await registry.connect(farmer).recordCustodyTransfer("AURA-P1", "EV-902B", manufacturer.address, sha256Bytes32("tr-p1"), "Ship");

    await registry.connect(manufacturer).registerProduct("PROD-UNIQ", "EV-903", ["AURA-P1"], sha256Bytes32("prod-1"));

    await expect(
      registry.connect(manufacturer).registerProduct("PROD-UNIQ", "EV-904", ["AURA-P1"], sha256Bytes32("prod-2")),
    )
      .to.be.revertedWithCustomError(registry, "DuplicateProduct")
      .withArgs("PROD-UNIQ");
  });

  it("17. Should verify matching SHA-256 record hashes accurately", async function () {
    const { registry, farmer, inspector, manufacturer, stranger } = await deployWithActorsFixture();
    const batchHash = sha256Bytes32("canonical-batch-json");
    const qaHash = sha256Bytes32("canonical-qa-json");
    const trHash = sha256Bytes32("canonical-transfer-json");
    const prodHash = sha256Bytes32("canonical-product-json");

    await registry.connect(farmer).registerHerbBatch("AURA-V1", "EV-1001", "GUDUCHI", batchHash);
    await registry.connect(inspector).recordQualityInspection("AURA-V1", "EV-1002", true, qaHash, "OK");
    await registry.connect(farmer).recordCustodyTransfer("AURA-V1", "EV-1002B", manufacturer.address, trHash, "Ship");
    await registry.connect(manufacturer).registerProduct("PROD-V1", "EV-1003", ["AURA-V1"], prodHash);

    // Public consumer (stranger) can verify without registration
    const [batchMatch, committedBatchHash] = await registry.connect(stranger).verifyBatchLatestHash("AURA-V1", trHash);
    expect(batchMatch).to.equal(true);
    expect(committedBatchHash).to.equal(trHash);

    const [evMatch] = await registry.connect(stranger).verifyEventHash("EV-1001", batchHash);
    expect(evMatch).to.equal(true);

    const [prodMatch] = await registry.connect(stranger).verifyProductHash("PROD-V1", prodHash);
    expect(prodMatch).to.equal(true);
  });

  it("18. Should detect modified record hash mismatches", async function () {
    const { registry, farmer, stranger } = await deployWithActorsFixture();
    const originalHash = sha256Bytes32("qty=50.000|region=WesternGhats");
    const tamperedHash = sha256Bytes32("qty=500.000|region=WesternGhats");

    await registry.connect(farmer).registerHerbBatch("AURA-T1", "EV-1101", "ASHWA", originalHash);

    const [batchMatch, committed] = await registry.connect(stranger).verifyBatchLatestHash("AURA-T1", tamperedHash);
    expect(batchMatch).to.equal(false);
    expect(committed).to.equal(originalHash);

    const [evMatch] = await registry.connect(stranger).verifyEventHash("EV-1101", tamperedHash);
    expect(evMatch).to.equal(false);
  });

  it("19. Should preserve immutable history and support append-only correction events", async function () {
    const { registry, farmer, transporter, inspector } = await deployWithActorsFixture();
    const h1 = sha256Bytes32("orig-collection");
    const h2 = sha256Bytes32("transfer-1");
    const hCorr = sha256Bytes32("corrected-collection");
    const hQa = sha256Bytes32("qa-pass");

    await registry.connect(farmer).registerHerbBatch("AURA-H1", "EV-1201", "ASHWA", h1);
    await registry.connect(farmer).appendCorrectionEvent("AURA-H1", "EV-1202", "EV-1201", hCorr, "Typo in region label");
    await registry.connect(farmer).recordCustodyTransfer("AURA-H1", "EV-1203", transporter.address, h2, "Ship");
    await registry.connect(inspector).recordQualityInspection("AURA-H1", "EV-1204", true, hQa, "Passed");

    expect(await registry.getBatchEventCount("AURA-H1")).to.equal(4n);
    const ids = await registry.getBatchEventIds("AURA-H1");
    expect(ids).to.deep.equal(["EV-1201", "EV-1202", "EV-1203", "EV-1204"]);

    // Original event EV-1201 must remain completely intact (not overwritten)
    const origEv = await registry.getSupplyEvent("EV-1201");
    expect(origEv.dataHash).to.equal(h1);

    const corrEv = await registry.getSupplyEvent("EV-1202");
    expect(corrEv.dataHash).to.equal(hCorr);
    expect(corrEv.previousHash).to.equal(h1);
  });

  it("20. Should enforce strict role boundaries and account revocation", async function () {
    const { registry, admin, farmer, transporter, manufacturer } = await deployWithActorsFixture();
    const h = sha256Bytes32("acl-test");

    await registry.connect(farmer).registerHerbBatch("AURA-ACL", "EV-1301", "ASHWA", h);

    // Wrong roles blocked
    await expect(
      registry.connect(farmer).recordQualityInspection("AURA-ACL", "EV-1302", true, h, "Self-approve"),
    ).to.be.revertedWithCustomError(registry, "UnauthorizedAccount");

    await expect(
      registry.connect(transporter).registerProduct("PROD-BAD", "EV-1303", ["AURA-ACL"], h),
    ).to.be.revertedWithCustomError(registry, "UnauthorizedAccount");

    await expect(
      registry.connect(manufacturer).registerHerbBatch("AURA-ACL2", "EV-1304", "TULSI", h),
    ).to.be.revertedWithCustomError(registry, "UnauthorizedAccount");

    // Revoked account blocked
    await registry.connect(admin).revokeAccount(farmer.address);
    const [, isAuth] = await registry.getAccountRole(farmer.address);
    expect(isAuth).to.equal(false);

    await expect(
      registry.connect(farmer).registerHerbBatch("AURA-ACL3", "EV-1305", "TULSI", h),
    ).to.be.revertedWithCustomError(registry, "UnauthorizedAccount");
  });

  it("21. Should reject registerProduct when manufacturer does not hold source batch custody", async function () {
    const { registry, farmer, processor, inspector, manufacturer } = await deployWithActorsFixture();
    await registry.connect(farmer).registerHerbBatch("AURA-CUST-1", "EV-1401", "ASHWA", sha256Bytes32("c14"));
    await registry.connect(farmer).recordCustodyTransfer("AURA-CUST-1", "EV-1402", processor.address, sha256Bytes32("t14"), "To processor");
    await registry.connect(inspector).recordQualityInspection("AURA-CUST-1", "EV-1403", true, sha256Bytes32("qa14"), "Approved");

    // Batch is still held by processor, NOT manufacturer
    await expect(
      registry.connect(manufacturer).registerProduct("PROD-UNAUTH-CUST", "EV-1404", ["AURA-CUST-1"], sha256Bytes32("p14")),
    )
      .to.be.revertedWithCustomError(registry, "UnauthorizedCustodian")
      .withArgs(manufacturer.address, processor.address);
  });

  it("22. Should allow repeated partial-batch usage across multiple distinct products and track lineage", async function () {
    const { registry, farmer, inspector, manufacturer } = await deployWithActorsFixture();
    await registry.connect(farmer).registerHerbBatch("AURA-PART-1", "EV-1501", "AMLA", sha256Bytes32("c15"));
    await registry.connect(inspector).recordQualityInspection("AURA-PART-1", "EV-1502", true, sha256Bytes32("qa15"), "Approved");
    await registry.connect(farmer).recordCustodyTransfer("AURA-PART-1", "EV-1503", manufacturer.address, sha256Bytes32("t15"), "To mfg");

    await registry.connect(manufacturer).registerProduct("PROD-PART-A", "EV-1504", ["AURA-PART-1"], sha256Bytes32("pa"));
    await registry.connect(manufacturer).registerProduct("PROD-PART-B", "EV-1505", ["AURA-PART-1"], sha256Bytes32("pb"));

    expect(await registry.getBatchProductIds("AURA-PART-1")).to.deep.equal(["PROD-PART-A", "PROD-PART-B"]);
    const counts = await registry.getTotalCounts();
    expect(counts[2]).to.equal(2n);
  });

  it("23. Should atomically revert multi-batch product if any ingredient lacks manufacturer custody", async function () {
    const { registry, farmer, processor, inspector, manufacturer } = await deployWithActorsFixture();
    await registry.connect(farmer).registerHerbBatch("AURA-MIX-OK", "EV-1601", "TULSI", sha256Bytes32("ok"));
    await registry.connect(inspector).recordQualityInspection("AURA-MIX-OK", "EV-1602", true, sha256Bytes32("qa-ok"), "Approved");
    await registry.connect(farmer).recordCustodyTransfer("AURA-MIX-OK", "EV-1603", manufacturer.address, sha256Bytes32("t-ok"), "To mfg");

    await registry.connect(farmer).registerHerbBatch("AURA-MIX-HOLD", "EV-1604", "NEEM", sha256Bytes32("hold"));
    await registry.connect(farmer).recordCustodyTransfer("AURA-MIX-HOLD", "EV-1605", processor.address, sha256Bytes32("t-hold"), "To proc");
    await registry.connect(inspector).recordQualityInspection("AURA-MIX-HOLD", "EV-1606", true, sha256Bytes32("qa-hold"), "Approved");

    await expect(
      registry.connect(manufacturer).registerProduct(
        "PROD-MIX-FAIL",
        "EV-1607",
        ["AURA-MIX-OK", "AURA-MIX-HOLD"],
        sha256Bytes32("mix-fail"),
      ),
    )
      .to.be.revertedWithCustomError(registry, "UnauthorizedCustodian")
      .withArgs(manufacturer.address, processor.address);

    // Ensure first batch was NOT mutated on revert
    expect(await registry.getBatchProductIds("AURA-MIX-OK")).to.deep.equal([]);
  });

  it("24. Should complete full 5-role pipeline from farmer through QA to manufacturer product anchoring", async function () {
    const { registry, farmer, transporter, processor, inspector, manufacturer } = await deployWithActorsFixture();
    await registry.connect(farmer).registerHerbBatch("AURA-E2E-1", "EV-1701", "ASHWAGANDHA", sha256Bytes32("e2e-col"));
    await registry.connect(farmer).recordCustodyTransfer("AURA-E2E-1", "EV-1702", transporter.address, sha256Bytes32("e2e-tr1"), "Pickup");
    await registry.connect(transporter).recordCustodyTransfer("AURA-E2E-1", "EV-1703", processor.address, sha256Bytes32("e2e-tr2"), "To plant");
    await registry.connect(processor).recordProcessing("AURA-E2E-1", "EV-1704", "SHADE_DRYING", sha256Bytes32("e2e-proc"), "Dried");
    await registry.connect(inspector).recordQualityInspection("AURA-E2E-1", "EV-1705", true, sha256Bytes32("e2e-qa"), "Lab pass");
    await registry.connect(processor).recordCustodyTransfer("AURA-E2E-1", "EV-1706", transporter.address, sha256Bytes32("e2e-tr3"), "Dispatch");
    await registry.connect(transporter).recordCustodyTransfer("AURA-E2E-1", "EV-1707", manufacturer.address, sha256Bytes32("e2e-tr4"), "Delivered");

    await registry.connect(manufacturer).registerProduct("PROD-E2E-1", "EV-1708", ["AURA-E2E-1"], sha256Bytes32("e2e-prod"));

    const batch = await registry.getBatch("AURA-E2E-1");
    expect(batch.currentCustodian).to.equal(manufacturer.address);
    expect(batch.qualityState).to.equal(QualityState.Approved);
    expect(batch.status).to.equal(BatchStatus.Manufactured);
    expect(await registry.getBatchEventCount("AURA-E2E-1")).to.equal(7n);
    expect(await registry.getBatchProductIds("AURA-E2E-1")).to.deep.equal(["PROD-E2E-1"]);
  });
});
